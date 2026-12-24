package com.omnipointer.app

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.util.DisplayMetrics
import android.view.WindowManager
import org.json.JSONArray
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.Socket
import java.net.SocketTimeoutException
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.concurrent.thread

const val HUB_PORT = 47811
const val DISCOVERY_PORT = 47810
const val PING_MS = 2000L

object Prefs {
    private fun p(ctx: Context) = ctx.getSharedPreferences("omnipointer", Context.MODE_PRIVATE)
    fun code(ctx: Context) = p(ctx).getString("code", "") ?: ""
    fun host(ctx: Context) = p(ctx).getString("host", "") ?: ""
    fun name(ctx: Context) = p(ctx).getString("name", null) ?: Build.MODEL
    fun deviceId(ctx: Context): String {
        val prefs = p(ctx)
        return prefs.getString("id", null) ?: UUID.randomUUID().toString().replace("-", "").take(12)
            .also { prefs.edit().putString("id", it).apply() }
    }
    fun save(ctx: Context, code: String, host: String, name: String) =
        p(ctx).edit().putString("code", code).putString("host", host).putString("name", name).apply()
    /** Disconnected on purpose (Disconnect button, or by the hub): don't reconnect by itself. */
    fun paused(ctx: Context) = p(ctx).getBoolean("paused", false)
    fun setPaused(ctx: Context, v: Boolean) = p(ctx).edit().putBoolean("paused", v).apply()
    /** The TV allowed this app's ADB key once, so the full keyboard can start by itself. */
    fun adbApproved(ctx: Context) = p(ctx).getBoolean("adbApproved", false)
    fun setAdbApproved(ctx: Context, v: Boolean) = p(ctx).edit().putBoolean("adbApproved", v).apply()
    /** The user agreed to the accessibility disclosure ([AccessibilityConsent]). */
    fun a11yConsent(ctx: Context) = p(ctx).getBoolean("a11yConsent", false)
    fun setA11yConsent(ctx: Context, v: Boolean) = p(ctx).edit().putBoolean("a11yConsent", v).apply()
}

/** Process-wide connection to the hub, shared by the UI, trackpad and accessibility service. */
object OmniHub {
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var connection: Connection? = null
    @Volatile var service: OmniAccessibilityService? = null
    @Volatile var status: String = "Not connected"; private set
    @Volatile var connected = false; private set
    val listeners = CopyOnWriteArrayList<(String, Boolean) -> Unit>()
    val active get() = connection != null

    /** The user pressed Connect. */
    fun connect(ctx: Context) {
        val code = Prefs.code(ctx)
        if (Crypto.normalize(code).length < 6) return
        Prefs.setPaused(ctx, false)
        start(ctx, code, manual = true)
    }

    fun connectIfConfigured(ctx: Context) {
        val code = Prefs.code(ctx)
        if (connection != null || Crypto.normalize(code).length < 6) return
        if (Prefs.paused(ctx)) setStatus("Disconnected. Press Connect to join again.", false)
        else start(ctx, code, manual = false)
    }

    private fun start(ctx: Context, code: String, manual: Boolean) {
        connection?.stop()
        val c = Connection(ctx.applicationContext, code, Prefs.host(ctx).ifBlank { null }, manual)
        connection = c
        c.start()
    }

    /** Leave the group until Connect is pressed again (Disconnect button, or the hub said bye). */
    fun disconnect(ctx: Context, text: String = "Disconnected. Press Connect to join again.") {
        Prefs.setPaused(ctx, true)
        connection?.stop()
        connection = null
        setStatus(text, false)
        deliver(JSONObject().put("t", "leave"))
    }

    internal fun isCurrent(c: Connection) = connection === c

    fun send(obj: JSONObject) = connection?.send(obj)

    fun sendSnapshot(base64: String, type: String) =
        send(JSONObject().put("t", "snapshot").put("i", 0).put("n", 1).put("type", type).put("image", base64))

    internal fun setStatus(text: String, ok: Boolean) {
        main.post {
            status = text
            connected = ok
            listeners.forEach { it(text, ok) }
        }
    }

    /** The accessibility service connected or went away: screens that show whether it's on redraw. */
    fun serviceChanged() {
        main.post { listeners.forEach { it(status, connected) } }
    }

    // Messages from the hub are applied on the main thread in order; consecutive pointer
    // positions are merged so a fast mouse can never build up a backlog (the "stuck" pointer).
    private val inbox = java.util.ArrayDeque<JSONObject>()
    private var drainPosted = false

    internal fun deliver(msg: JSONObject) {
        synchronized(inbox) {
            val last = inbox.peekLast()
            if (msg.optString("t") == "pos" && last != null && last.optString("t") == "pos") inbox.pollLast()
            inbox.addLast(msg)
            if (drainPosted) return
            drainPosted = true
        }
        main.post(drain)
    }

    private val drain = Runnable {
        val batch: List<JSONObject>
        synchronized(inbox) {
            batch = ArrayList(inbox)
            inbox.clear()
            drainPosted = false
        }
        val s = service
        for (m in batch) s?.handle(m)
    }

    /** Whether this device can show the shared pointer right now; the hub skips it otherwise. */
    fun availability(ctx: Context): Pair<Boolean, String> {
        if (service == null) return false to "accessibility off"
        val pm = ctx.getSystemService(Context.POWER_SERVICE) as PowerManager
        return if (pm.isInteractive) true to "" else false to "screen off"
    }

    fun reportStatus(ctx: Context) {
        val (ok, reason) = availability(ctx)
        send(JSONObject().put("t", "status").put("accepting", ok).put("reason", reason))
    }

    fun reportScreen(ctx: Context) {
        val (w, h) = screenSize(ctx)
        send(JSONObject().put("t", "monitors").put("monitors", JSONArray().put(JSONArray(listOf(0, 0, w, h)))))
    }
}

class Connection(private val ctx: Context, private val code: String, private val manualHost: String?,
                 @Volatile private var manual: Boolean) {
    @Volatile private var running = true
    @Volatile private var channel: Crypto.SecureChannel? = null
    @Volatile private var socket: Socket? = null
    private val sender = java.util.concurrent.Executors.newSingleThreadExecutor()

    fun start() {
        thread(name = "omp-conn", isDaemon = true) { loop() }
    }

    fun stop() {
        running = false
        try { socket?.close() } catch (_: Exception) {}
    }

    fun send(obj: JSONObject) {
        val ch = channel ?: return
        sender.execute {
            try { ch.send(obj) } catch (_: Exception) { try { socket?.close() } catch (_: Exception) {} }
        }
    }

    private fun loop() {
        status("Preparing keys…", false)
        val master = try { Crypto.master(code) } catch (e: Exception) {
            status("Invalid Group ID: ${e.message}", false); return
        }
        val tag = Crypto.groupTag(master)
        var delay = 1000L
        while (running) {
            try {
                var target: Pair<String, Int>? = manualHost?.let { it to HUB_PORT }
                if (target == null) {
                    status("Searching for the hub on this Wi-Fi…", false)
                    target = discover(tag)
                }
                if (target != null) {
                    session(target.first, target.second, master)
                    delay = 1000L
                }
            } catch (e: Exception) {
                if (running) status("Disconnected: ${e.message ?: e.javaClass.simpleName}", false)
            } finally {
                channel = null
                try { socket?.close() } catch (_: Exception) {}
                OmniHub.deliver(JSONObject().put("t", "leave"))
                if (OmniHub.isCurrent(this)) {
                    KeyInjector.hubLost()
                    Transfers.connectionLost()
                    ClipSync.enabled = false
                }
            }
            if (!running) break
            Thread.sleep(delay)
            delay = minOf(delay * 2, 10_000L)
        }
        status("Not connected", false)
    }

    /** Only the current connection may update what the app shows. */
    private fun status(text: String, ok: Boolean) {
        if (OmniHub.isCurrent(this)) OmniHub.setStatus(text, ok)
    }

    private fun session(host: String, port: Int, master: ByteArray) {
        val s = Socket()
        socket = s
        s.tcpNoDelay = true
        s.connect(InetSocketAddress(host, port), 5000)
        s.soTimeout = 10_000
        val ch = Crypto.clientHandshake(s, master)
        ch.send(hello())
        val welcome = try { ch.recv() } catch (e: java.io.EOFException) {
            throw IllegalStateException("hub refused us – check the Group ID")
        }
        if (welcome.optString("t") == "bye") return kicked()
        if (welcome.optString("t") != "welcome") throw IllegalStateException("unexpected reply")
        channel = ch
        status("Connected to ${welcome.optString("name")} ($host)", true)
        thread(name = "omp-ping", isDaemon = true) {
            try {
                while (channel === ch) {
                    Thread.sleep(PING_MS)  // the hub frees the pointer if a device goes quiet
                    if (channel === ch) ch.send(JSONObject().put("t", "ping"))
                }
            } catch (_: Exception) {}
        }
        while (running) {
            val msg = ch.recv()
            when (val t = msg.optString("t")) {
                "pong" -> {}
                "bye" -> return kicked()
                "keys" -> KeyInjector.fromHub(msg.optString("state"), msg.optString("text"))
                "clip" -> ClipSync.fromHub(ctx, msg.optString("text"))
                "options" -> ClipSync.enabled = msg.optBoolean("clipboard")
                "notice" -> Transfers.toast(ctx, msg.optString("text"))
                else -> if (t.startsWith("xfer_")) Transfers.handle(ctx, msg) else OmniHub.deliver(msg)
            }
        }
    }

    /** The hub disconnected this device from its layout page: stay out until Connect is pressed. */
    private fun kicked() {
        running = false
        if (OmniHub.isCurrent(this)) {
            main.post { OmniHub.disconnect(ctx, "Disconnected by the hub. Press Connect to join again.") }
        }
    }

    private val main = Handler(Looper.getMainLooper())

    private fun hello(): JSONObject {
        val tv = ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK)
        val (w, h) = screenSize(ctx)
        val (accepting, reason) = OmniHub.availability(ctx)
        val msg = JSONObject()
            .put("t", "hello").put("v", 2)
            .put("id", Prefs.deviceId(ctx))
            .put("name", Prefs.name(ctx))
            .put("platform", if (tv) "firetv" else "android")
            .put("capture", if (tv) "none" else "trackpad")
            .put("monitors", JSONArray().put(JSONArray(listOf(0, 0, w, h))))
            .put("accepting", accepting).put("reason", reason)
            .put("manual", manual)
        manual = false   // later attempts are automatic retries
        // Phones have dense screens: start them at their dp size so the pointer speed feels natural.
        if (!tv) msg.put("scale", 1.0 / ctx.resources.displayMetrics.density)
        return msg
    }

    private fun discover(tag: String): Pair<String, Int>? {
        DatagramSocket().use { sock ->
            sock.broadcast = true
            sock.soTimeout = 500
            val payload = JSONObject().put("t", "discover").put("g", tag).toString().toByteArray()
            val targets = mutableSetOf<InetAddress>(InetAddress.getByName("255.255.255.255"))
            try {
                for (ni in NetworkInterface.getNetworkInterfaces()) {
                    if (!ni.isUp || ni.isLoopback) continue
                    ni.interfaceAddresses.mapNotNullTo(targets) { it.broadcast }
                }
            } catch (_: Exception) {}
            repeat(5) {
                for (addr in targets) {
                    try { sock.send(DatagramPacket(payload, payload.size, addr, DISCOVERY_PORT)) } catch (_: Exception) {}
                }
                try {
                    while (true) {
                        val buf = ByteArray(4096)
                        val pkt = DatagramPacket(buf, buf.size)
                        sock.receive(pkt)
                        val msg = JSONObject(String(pkt.data, 0, pkt.length))
                        if (msg.optString("t") == "here" && msg.optString("g") == tag) {
                            return pkt.address.hostAddress!! to msg.optInt("port", HUB_PORT)
                        }
                    }
                } catch (_: SocketTimeoutException) {
                } catch (_: Exception) {}
            }
        }
        return null
    }
}

fun screenSize(ctx: Context): Pair<Int, Int> {
    val wm = ctx.getSystemService(Context.WINDOW_SERVICE) as WindowManager
    return if (Build.VERSION.SDK_INT >= 30) {
        val b = wm.maximumWindowMetrics.bounds
        b.width() to b.height()
    } else {
        val dm = DisplayMetrics()
        @Suppress("DEPRECATION")
        wm.defaultDisplay.getRealMetrics(dm)
        dm.widthPixels to dm.heightPixels
    }
}
