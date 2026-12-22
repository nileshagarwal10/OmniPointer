package com.omnipointer.app

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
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
}

/** Process-wide connection to the hub, shared by the UI, trackpad and accessibility service. */
object OmniHub {
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var connection: Connection? = null
    @Volatile var service: OmniAccessibilityService? = null
    @Volatile var status: String = "Not connected"; private set
    @Volatile var connected = false; private set
    val listeners = CopyOnWriteArrayList<(String, Boolean) -> Unit>()

    fun connect(ctx: Context) {
        val code = Prefs.code(ctx)
        if (Crypto.normalize(code).length < 6) return
        connection?.stop()
        connection = Connection(ctx.applicationContext, code, Prefs.host(ctx).ifBlank { null }).also { it.start() }
    }

    fun connectIfConfigured(ctx: Context) {
        if (connection == null) connect(ctx)
    }

    fun send(obj: JSONObject) = connection?.send(obj)

    internal fun setStatus(text: String, ok: Boolean) {
        main.post {
            status = text
            connected = ok
            listeners.forEach { it(text, ok) }
        }
    }

    internal fun deliver(msg: JSONObject) {
        main.post { service?.handle(msg) }
    }
}

class Connection(private val ctx: Context, private val code: String, private val manualHost: String?) {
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
        OmniHub.setStatus("Preparing keys…", false)
        val master = try { Crypto.master(code) } catch (e: Exception) {
            OmniHub.setStatus("Invalid Group ID: ${e.message}", false); return
        }
        val tag = Crypto.groupTag(master)
        var delay = 1000L
        while (running) {
            try {
                var target: Pair<String, Int>? = manualHost?.let { it to HUB_PORT }
                if (target == null) {
                    OmniHub.setStatus("Searching for the hub on this Wi-Fi…", false)
                    target = discover(tag)
                }
                if (target != null) {
                    session(target.first, target.second, master)
                    delay = 1000L
                }
            } catch (e: Exception) {
                OmniHub.setStatus("Disconnected: ${e.message ?: e.javaClass.simpleName}", false)
            } finally {
                channel = null
                try { socket?.close() } catch (_: Exception) {}
                OmniHub.deliver(JSONObject().put("t", "leave"))
            }
            if (!running) break
            Thread.sleep(delay)
            delay = minOf(delay * 2, 10_000L)
        }
        OmniHub.setStatus("Not connected", false)
    }

    private fun session(host: String, port: Int, master: ByteArray) {
        val s = Socket()
        socket = s
        s.tcpNoDelay = true
        s.connect(InetSocketAddress(host, port), 5000)
        s.soTimeout = 20_000
        val ch = Crypto.clientHandshake(s, master)
        ch.send(hello())
        val welcome = try { ch.recv() } catch (e: java.io.EOFException) {
            throw IllegalStateException("hub refused us – check the Group ID")
        }
        if (welcome.optString("t") != "welcome") throw IllegalStateException("unexpected reply")
        channel = ch
        OmniHub.setStatus("Connected to ${welcome.optString("name")} ($host)", true)
        thread(name = "omp-ping", isDaemon = true) {
            try {
                while (channel === ch) {
                    Thread.sleep(5000)
                    if (channel === ch) ch.send(JSONObject().put("t", "ping"))
                }
            } catch (_: Exception) {}
        }
        while (running) {
            val msg = ch.recv()
            if (msg.optString("t") != "pong") OmniHub.deliver(msg)
        }
    }

    private fun hello(): JSONObject {
        val tv = ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK)
        val (w, h) = screenSize(ctx)
        return JSONObject()
            .put("t", "hello").put("v", 1)
            .put("id", Prefs.deviceId(ctx))
            .put("name", Prefs.name(ctx))
            .put("platform", if (tv) "firetv" else "android")
            .put("capture", if (tv) "none" else "trackpad")
            .put("monitors", JSONArray().put(JSONArray(listOf(0, 0, w, h))))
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
