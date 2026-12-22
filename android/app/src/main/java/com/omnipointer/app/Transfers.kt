package com.omnipointer.app

import android.Manifest
import android.content.ContentValues
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.util.Log
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.OutputStream
import java.util.Base64
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.Semaphore
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/**
 * Files to and from the other devices, through the hub (the same messages as omnipointer/files.py).
 * Received files go to Download/OmniPointer; files shared to OmniPointer go to the computer the pointer
 * was on last.
 */
object Transfers {
    private const val CHUNK = 64 * 1024
    private const val WINDOW = 12
    private val main = Handler(Looper.getMainLooper())
    private val disk = Executors.newSingleThreadExecutor()   // received data is written in order
    private val incoming = ConcurrentHashMap<String, Incoming>()
    private val outgoing = ConcurrentHashMap<String, Outgoing>()
    private val offers = ConcurrentHashMap<String, List<Shared>>()
    private val BAD = Regex("[<>:\"|?*\\x00-\\x1f]")

    class Shared(val uri: Uri, val name: String, val size: Long)

    /** Progress of files shared from here: (offer, state "sending"|"done"|"failed", text, 0..1). */
    val listeners = CopyOnWriteArrayList<(String, String, String, Float) -> Unit>()

    /** Messages from the hub, on the connection's thread. */
    fun handle(ctx: Context, msg: JSONObject) {
        val id = msg.optString("id")
        when (msg.optString("t")) {
            "xfer_start" -> incoming[id] = Incoming(ctx.applicationContext, id, msg.optString("from", "another device"),
                msg.optJSONArray("files")?.length() ?: 0)
            "xfer_file" -> incoming[id]?.let { inc -> val name = msg.optString("name"); disk.execute { step(inc) { inc.open(name) } } }
            "xfer_data" -> incoming[id]?.let { inc ->
                val seq = msg.optInt("seq")
                val data = msg.optString("data")
                disk.execute {
                    step(inc) {
                        inc.write(Base64.getDecoder().decode(data))
                        OmniHub.send(JSONObject().put("t", "xfer_ack").put("id", id).put("seq", seq).put("n", inc.received))
                    }
                }
            }
            "xfer_end" -> incoming[id]?.let { inc -> disk.execute { step(inc) { inc.close(); finish(inc, true, "") } } }
            "xfer_error", "xfer_cancel" -> {
                val error = msg.optString("error").ifEmpty { "cancelled" }
                incoming[id]?.let { inc -> disk.execute { inc.discard(); finish(inc, false, error) } }
                outgoing.remove(id)?.stop(error)
            }
            "xfer_get" -> {
                val items = offers.remove(msg.optString("offer"))
                if (items == null) {
                    OmniHub.send(JSONObject().put("t", "xfer_error").put("id", id).put("error", "those files aren't available any more"))
                } else {
                    outgoing[id] = Outgoing(ctx.applicationContext, id, msg.optString("offer"), msg.optString("to"), items).also { it.start() }
                }
            }
            "xfer_ack" -> outgoing[id]?.ack(msg.optLong("n"))
            "xfer_done" -> outgoing.remove(id)?.let {
                if (msg.optBoolean("ok")) it.finished() else it.stop(msg.optString("error").ifEmpty { "it didn't arrive" })
            }
        }
    }

    /** Files shared to OmniPointer (Android's Share menu). Returns the offer id, or null if there's nothing to send. */
    fun share(ctx: Context, uris: List<Uri>): String? {
        val items = uris.mapNotNull { describe(ctx, it) }
        if (items.isEmpty()) return null
        val offer = UUID.randomUUID().toString().replace("-", "").take(12)
        offers[offer] = items
        val files = JSONArray()
        items.forEach { files.put(JSONObject().put("name", it.name).put("size", it.size)) }
        OmniHub.send(JSONObject().put("t", "xfer_offer").put("offer", offer).put("files", files).put("total", items.sumOf { it.size }))
        return offer
    }

    /** The connection to the hub ended: transfers through it can't finish. */
    fun connectionLost() {
        incoming.values.forEach { inc -> disk.execute { inc.discard(); finish(inc, false, "disconnected from the hub") } }
        outgoing.keys.toList().forEach { outgoing.remove(it)?.stop("disconnected from the hub") }
    }

    fun toast(ctx: Context, text: String) = main.post { Toast.makeText(ctx.applicationContext, text, Toast.LENGTH_LONG).show() }

    private fun describe(ctx: Context, uri: Uri): Shared? = try {
        var name: String? = null
        var size = 0L
        ctx.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                name = c.getString(0)
                if (!c.isNull(1)) size = c.getLong(1)
            }
        }
        Shared(uri, name ?: uri.lastPathSegment ?: "file", size)
    } catch (e: Exception) {
        Log.w("OmniPointer", "can't share $uri", e)
        null
    }

    private fun step(inc: Incoming, block: () -> Unit) {
        if (inc.failed) return
        try {
            block()
        } catch (e: Exception) {
            Log.w("OmniPointer", "receiving files failed", e)
            inc.discard()
            finish(inc, false, "can't save: ${e.message ?: e.javaClass.simpleName}")
        }
    }

    private fun finish(inc: Incoming, ok: Boolean, error: String) {
        inc.failed = !ok
        if (incoming.remove(inc.id) == null) return
        OmniHub.send(JSONObject().put("t", "xfer_done").put("id", inc.id).put("ok", ok).put("error", error))
        val what = if (inc.count == 1) inc.first ?: "1 file" else "${inc.count} files"
        toast(inc.ctx, if (ok) "Received $what from ${inc.from} → ${inc.where}" else "Couldn't receive files from ${inc.from}: $error")
    }

    fun safeParts(name: String): List<String> {
        val parts = name.split(Regex("[\\\\/]+")).map { BAD.replace(it, "_").trim().trimEnd('.', ' ').take(200) }
            .filter { it.isNotEmpty() && it != "." && it != ".." }
        if (parts.isEmpty()) throw IOException("bad file name")
        return parts
    }

    /** One transfer arriving here. Runs on the [disk] thread. */
    private class Incoming(val ctx: Context, val id: String, val from: String, val count: Int) {
        @Volatile var failed = false
        var received = 0L
        var first: String? = null
        var where = "Download/OmniPointer"
        private var out: OutputStream? = null
        private var pending: Uri? = null              // Android 10+: a MediaStore download being written
        private var part: Pair<File, File>? = null    // Android 9: (file.part, file)

        fun open(name: String) {
            close()
            val parts = safeParts(name)
            val file = parts.last()
            if (first == null) first = file
            if (Build.VERSION.SDK_INT >= 29) {
                val values = ContentValues().apply {
                    put(MediaStore.MediaColumns.DISPLAY_NAME, file)
                    put(MediaStore.MediaColumns.RELATIVE_PATH,
                        (listOf(Environment.DIRECTORY_DOWNLOADS, "OmniPointer") + parts.dropLast(1)).joinToString("/") + "/")
                    put(MediaStore.MediaColumns.IS_PENDING, 1)
                }
                val uri = ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    ?: throw IOException("can't create $file")
                pending = uri
                out = ctx.contentResolver.openOutputStream(uri) ?: throw IOException("can't write $file")
            } else {
                val base = legacyFolder()
                val dir = File(base, parts.dropLast(1).joinToString(File.separator)).apply { mkdirs() }
                val target = claim(File(dir, file))
                part = File(dir, target.name + ".part") to target
                out = FileOutputStream(part!!.first)
            }
        }

        fun write(data: ByteArray) {
            (out ?: throw IOException("data before a file")).write(data)
            received += data.size
        }

        fun close() {
            out?.close()
            out = null
            pending?.let { ctx.contentResolver.update(it, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null) }
            pending = null
            part?.let { (p, f) -> if (!p.renameTo(f)) throw IOException("can't save ${f.name}") }
            part = null
        }

        fun discard() {
            failed = true
            try { out?.close() } catch (_: Exception) {}
            out = null
            pending?.let { try { ctx.contentResolver.delete(it, null, null) } catch (_: Exception) {} }
            pending = null
            part?.let { (p, f) -> p.delete(); f.delete() }
            part = null
        }

        /** Android 9 (Fire OS 7): Download/OmniPointer once storage access is granted (the hub does it over
         *  ADB; it takes effect when the app restarts), otherwise the app's own folder, which needs nothing. */
        private fun legacyFolder(): File {
            if (ctx.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED) {
                @Suppress("DEPRECATION")
                val pub = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "OmniPointer")
                if ((pub.isDirectory || pub.mkdirs()) && pub.canWrite()) return pub.also { where = "Download/OmniPointer" }
            }
            val own = File(ctx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: ctx.filesDir, "OmniPointer")
            where = own.path.substringAfter("/0/")
            return own
        }

        /** Creates [f], or "name (2).ext" and so on when it's taken, so no other transfer picks the same name:
         *  the empty file stands in for the one still arriving. */
        private fun claim(f: File): File {
            val stem = f.nameWithoutExtension
            val ext = if (f.extension.isEmpty()) "" else ".${f.extension}"
            for (i in 1 until 10_000) {
                val c = if (i == 1) f else File(f.parentFile, "$stem ($i)$ext")
                if (c.createNewFile()) return c
            }
            throw IOException("too many files named ${f.name}")
        }
    }

    /** Files shared from here, at most WINDOW chunks ahead of the receiver. */
    private class Outgoing(val ctx: Context, val id: String, val offer: String, val to: String, val items: List<Shared>) {
        private val window = Semaphore(WINDOW)
        private val total = items.sumOf { it.size }.coerceAtLeast(1)
        @Volatile private var stopped = false

        fun start() = thread(name = "omp-share") {
            try {
                var seq = 0
                val buf = ByteArray(CHUNK)
                items.forEachIndexed { i, item ->
                    OmniHub.send(JSONObject().put("t", "xfer_file").put("id", id).put("i", i).put("name", item.name).put("size", item.size))
                    (ctx.contentResolver.openInputStream(item.uri) ?: throw IOException("can't open ${item.name}")).use { input ->
                        while (true) {
                            val n = input.read(buf)
                            if (n < 0) break
                            if (n == 0) continue
                            if (!window.tryAcquire(60, TimeUnit.SECONDS)) throw IOException("${to.ifEmpty { "the computer" }} stopped answering")
                            if (stopped) return@thread
                            OmniHub.send(JSONObject().put("t", "xfer_data").put("id", id).put("seq", seq++)
                                .put("data", Base64.getEncoder().encodeToString(buf.copyOf(n))))
                        }
                    }
                }
                OmniHub.send(JSONObject().put("t", "xfer_end").put("id", id))
            } catch (e: Exception) {
                if (!stopped) {
                    OmniHub.send(JSONObject().put("t", "xfer_error").put("id", id).put("error", e.message ?: "can't read the file"))
                    outgoing.remove(id)
                    stop(e.message ?: "can't read the file")
                }
            }
        }

        fun ack(received: Long) {
            window.release()
            val f = (received.toFloat() / total).coerceIn(0f, 1f)
            listeners.forEach { it(offer, "sending", "Sending to $to… ${(f * 100).toInt()}%", f) }
        }

        fun finished() = listeners.forEach { it(offer, "done", "Sent to $to. It's in Downloads › OmniPointer there.", 1f) }

        fun stop(error: String) {
            stopped = true
            window.release(WINDOW)
            listeners.forEach { it(offer, "failed", "Not sent: $error", 0f) }
        }
    }
}
