package com.omnipointer.app

import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/**
 * Full keyboard on TVs: starts [InputHelper] through the device's own ADB and sends it key, scroll and
 * screenshot commands. Android before 13 gives accessibility services no way to press arrow keys, OK or
 * Back in other apps, and Fire TV apps are driven by exactly those keys.
 *
 * The first start asks "Allow USB debugging?" on the TV, so it only happens when the user asks for it;
 * once allowed, it starts by itself (also after restarts).
 */
object KeyInjector {
    enum class State { OFF, STARTING, ASKING, READY, FAILED }

    @Volatile var state = State.OFF; private set
    @Volatile var detail = ""; private set
    val listeners = CopyOnWriteArrayList<() -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val writer = Executors.newSingleThreadExecutor()   // keys arrive on the main thread: no network there
    @Volatile private var link: AdbLink? = null
    @Volatile private var helper: AdbLink.Stream? = null
    @Volatile private var generation = 0
    private var retries = 0
    private var readyAt = 0L

    val ready get() = state == State.READY

    fun adbEnabled(ctx: Context) =
        Settings.Global.getInt(ctx.contentResolver, Settings.Global.ADB_ENABLED, 0) == 1

    /** [asked]: the user pressed the button, so showing the approval prompt is expected. */
    fun start(ctx: Context, asked: Boolean) {
        val app = ctx.applicationContext
        if (state == State.READY || state == State.STARTING || state == State.ASKING) return
        if (!asked && !Prefs.adbApproved(app)) return
        if (!adbEnabled(app)) {
            set(State.FAILED, "Turn on ADB debugging first (Settings > My Fire TV > Developer options).")
            return
        }
        if (asked) retries = 0
        set(State.STARTING, "")
        worker.execute { run(app) }
    }

    private fun run(ctx: Context) {
        try {
            val key = AdbKey.loadOrCreate(ctx.filesDir)
            val l = AdbLink.connect("127.0.0.1", 5555, key, "OmniPointer@${Build.MODEL}", 90_000) {
                set(State.ASKING, "On the TV, tick \"Always allow from this computer\" and choose OK.")
            }
            Prefs.setAdbApproved(ctx, true)
            val gen = ++generation
            val started = CountDownLatch(1)
            val ok = AtomicBoolean(false)
            val problem = AtomicReference("")
            val apk = ctx.applicationInfo.sourceDir
            val s = l.open("shell:CLASSPATH=$apk exec app_process /system/bin --nice-name=omnipointer-input " +
                InputHelper::class.java.name,
                onLine = { line ->
                    when {
                        line == "ready" -> { ok.set(true); started.countDown() }
                        line.startsWith("shot ") -> OmniHub.sendSnapshot(line.substring(5), "image/jpeg")
                        line.startsWith("error") -> { problem.set(line); Log.w("OmniPointer", "input helper: $line") }
                    }
                },
                onClose = { started.countDown(); onLost(ctx, gen) })
            if (!started.await(15, TimeUnit.SECONDS) || !ok.get()) {
                l.close()
                throw IllegalStateException(problem.get().ifEmpty { "the input helper didn't start" })
            }
            link = l
            helper = s
            readyAt = SystemClock.uptimeMillis()
            set(State.READY, "")
        } catch (e: java.net.SocketTimeoutException) {
            set(State.FAILED, "Not allowed on the TV yet. Select the button again and choose OK on the TV.")
        } catch (e: java.net.ConnectException) {
            set(State.FAILED, "ADB debugging isn't reachable. Turn it on in Developer options.")
        } catch (e: Exception) {
            Log.w("OmniPointer", "full keyboard unavailable", e)
            set(State.FAILED, if (state == State.ASKING) "Not allowed on the TV." else (e.message ?: e.javaClass.simpleName))
        }
    }

    /** The helper stopped after it was running (e.g. the TV went to sleep): start it again a few times. */
    private fun onLost(ctx: Context, gen: Int) {
        if (gen != generation || state != State.READY) return
        helper = null
        link?.close()
        link = null
        set(State.OFF, "")
        if (SystemClock.uptimeMillis() - readyAt > 60_000) retries = 0   // ran fine for a while
        if (retries++ < 5) main.postDelayed({ start(ctx, asked = false) }, 2000L * retries)
    }

    fun stop() {
        generation++
        helper = null
        link?.close()
        link = null
        set(State.OFF, "")
    }

    private fun command(line: String): Boolean {
        val h = helper ?: return false
        writer.execute { h.write("$line\n".toByteArray()) }
        return true
    }

    fun key(down: Boolean, code: Int, meta: Int) = ready && command("k ${if (down) 1 else 0} $code $meta")
    fun wheel(x: Float, y: Float, v: Float, h: Float) = ready && command("w $x $y $v $h")
    fun screenshot(width: Int) = ready && command("s $width")

    private fun set(s: State, text: String) {
        state = s
        detail = text
        main.post { listeners.forEach { it() } }
    }
}
