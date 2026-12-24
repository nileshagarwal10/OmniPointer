package com.omnipointer.app

import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.DataInputStream
import java.io.File
import java.io.IOException
import java.math.BigInteger
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.PrivateKey
import java.security.Signature
import java.security.interfaces.RSAPublicKey
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.X509EncodedKeySpec
import java.util.ArrayDeque
import java.util.Base64
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** This app's ADB key: the device shows "Allow USB debugging?" for it once. */
class AdbKey(private val private: PrivateKey, val public: RSAPublicKey) {
    companion object {
        private val SHA1_DIGEST_INFO = byteArrayOf(
            0x30, 0x21, 0x30, 0x09, 0x06, 0x05, 0x2b, 0x0e, 0x03, 0x02, 0x1a, 0x05, 0x00, 0x04, 0x14)

        fun loadOrCreate(dir: File): AdbKey {
            val priv = File(dir, "adbkey.pk8")
            val pub = File(dir, "adbkey.x509")
            val kf = KeyFactory.getInstance("RSA")
            if (priv.exists() && pub.exists()) {
                try {
                    return AdbKey(kf.generatePrivate(PKCS8EncodedKeySpec(priv.readBytes())),
                        kf.generatePublic(X509EncodedKeySpec(pub.readBytes())) as RSAPublicKey)
                } catch (_: Exception) {
                }
            }
            val kp = KeyPairGenerator.getInstance("RSA").apply { initialize(2048) }.generateKeyPair()
            priv.writeBytes(kp.private.encoded)
            pub.writeBytes(kp.public.encoded)
            return AdbKey(kp.private, kp.public as RSAPublicKey)
        }
    }

    /** adbd verifies the token as a SHA-1 digest: a PKCS#1 v1.5 signature over DigestInfo + token. */
    fun sign(token: ByteArray): ByteArray = Signature.getInstance("NONEwithRSA").run {
        initSign(private)
        update(SHA1_DIGEST_INFO)
        update(token)
        sign()
    }

    /** adb's public key format: base64 of the mincrypt RSAPublicKey struct (little endian), then " name". */
    fun adbPublicKey(name: String): ByteArray {
        val words = 64   // 2048-bit modulus, the only size adbd accepts
        val n = public.modulus
        val r32 = BigInteger.ONE.shiftLeft(32)
        val n0inv = r32.subtract(n.mod(r32).modInverse(r32)).toInt()   // -1 / n[0] mod 2^32
        val rr = BigInteger.ONE.shiftLeft(32 * words * 2).mod(n)      // R^2 mod n, R = 2^2048
        val buf = ByteBuffer.allocate(4 * (3 + 2 * words)).order(ByteOrder.LITTLE_ENDIAN)
        buf.putInt(words).putInt(n0inv)
        for (v in listOf(n, rr)) {
            var x = v
            repeat(words) {
                buf.putInt(x.toInt())
                x = x.shiftRight(32)
            }
        }
        buf.putInt(public.publicExponent.toInt())
        return (Base64.getEncoder().encodeToString(buf.array()) + " " + name + "\u0000").toByteArray()
    }
}

/**
 * adbd closed the connection before answering. Fire OS 7.6.6.9+ and 8.1.0.3+ do that to every ADB
 * connection that comes from the TV itself; another machine on the network (the hub) is still accepted.
 */
class AdbRefused : IOException("this TV doesn't accept ADB connections from its own apps")

/**
 * A minimal client for adbd over TCP (the device's own "ADB debugging" on 127.0.0.1:5555): enough to
 * start one shell command and talk to it through its stdin/stdout. Uses only java.* APIs.
 */
class AdbLink private constructor(private val sock: Socket) : Closeable {
    companion object {
        const val CNXN = 0x4e584e43
        const val AUTH = 0x48545541
        const val OPEN = 0x4e45504f
        const val OKAY = 0x59414b4f
        const val CLSE = 0x45534c43
        const val WRTE = 0x45545257
        const val VERSION = 0x01000000
        const val MAX_DATA = 4096
        const val AUTH_TOKEN = 1
        const val AUTH_SIGNATURE = 2
        const val AUTH_RSAPUBLICKEY = 3

        /**
         * Connects and authenticates. If the device doesn't know this key yet it asks the user
         * ("Allow USB debugging?"): [onPrompt] runs and the answer is awaited for up to [approvalMs].
         */
        fun connect(host: String, port: Int, key: AdbKey, name: String, approvalMs: Int,
                    onPrompt: () -> Unit = {}): AdbLink {
            val sock = Socket()
            sock.tcpNoDelay = true
            sock.connect(InetSocketAddress(host, port), 3000)
            val link = AdbLink(sock)
            try {
                link.handshake(key, name, approvalMs, onPrompt)
            } catch (e: Exception) {
                link.close()
                throw e
            }
            return link
        }
    }

    class Message(val cmd: Int, val arg0: Int, val arg1: Int, val data: ByteArray)

    private val input = DataInputStream(BufferedInputStream(sock.getInputStream()))
    private val output = sock.getOutputStream()
    private val streams = ConcurrentHashMap<Int, Stream>()
    private var nextId = 1
    @Volatile private var maxData = MAX_DATA
    @Volatile var closed = false; private set

    private fun send(cmd: Int, arg0: Int, arg1: Int, data: ByteArray = ByteArray(0)) {
        var sum = 0
        for (b in data) sum += b.toInt() and 0xFF
        val hdr = ByteBuffer.allocate(24).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(cmd).putInt(arg0).putInt(arg1).putInt(data.size).putInt(sum).putInt(cmd.inv())
        synchronized(output) {
            output.write(hdr.array())
            output.write(data)
            output.flush()
        }
    }

    private fun receive(): Message {
        val hdr = ByteArray(24)
        input.readFully(hdr)
        val b = ByteBuffer.wrap(hdr).order(ByteOrder.LITTLE_ENDIAN)
        val cmd = b.int
        val arg0 = b.int
        val arg1 = b.int
        val len = b.int
        b.int
        if (b.int != cmd.inv() || len < 0 || len > (1 shl 20)) throw IOException("bad ADB packet")
        val data = ByteArray(len)
        input.readFully(data)
        return Message(cmd, arg0, arg1, data)
    }

    private fun handshake(key: AdbKey, name: String, approvalMs: Int, onPrompt: () -> Unit) {
        sock.soTimeout = 10_000
        var answered = false
        try {
            send(CNXN, VERSION, MAX_DATA, "host::\u0000".toByteArray())
            var signed = false
            while (true) {
                val m = receive()
                answered = true
                when {
                    m.cmd == CNXN -> {
                        maxData = m.arg1.coerceIn(256, MAX_DATA)
                        sock.soTimeout = 0
                        thread(name = "omp-adb", isDaemon = true) { readLoop() }
                        return
                    }
                    m.cmd == AUTH && m.arg0 == AUTH_TOKEN && !signed -> {
                        signed = true
                        send(AUTH, AUTH_SIGNATURE, 0, key.sign(m.data))
                    }
                    m.cmd == AUTH && m.arg0 == AUTH_TOKEN -> {
                        send(AUTH, AUTH_RSAPUBLICKEY, 0, key.adbPublicKey(name))
                        onPrompt()
                        sock.soTimeout = approvalMs
                    }
                    else -> throw IOException("unexpected ADB reply")
                }
            }
        } catch (e: IOException) {
            // "Connection reset" / "Broken pipe" before adbd said anything: it turned us away
            if (!answered && e !is java.net.SocketTimeoutException) throw AdbRefused()
            throw e
        }
    }

    private fun readLoop() {
        try {
            while (true) {
                val m = receive()
                val s = streams[m.arg1] ?: continue
                when (m.cmd) {
                    OKAY -> s.onOkay(m.arg0)
                    WRTE -> {
                        send(OKAY, s.localId, s.remoteId)
                        s.onData(m.data)
                    }
                    CLSE -> {
                        streams.remove(s.localId)
                        s.onClosed()
                    }
                }
            }
        } catch (_: Exception) {
        } finally {
            close()
        }
    }

    /** Opens a service such as "shell:command"; throws if the device refuses it. */
    fun open(service: String, onLine: (String) -> Unit = {}, onClose: () -> Unit = {}, timeoutMs: Long = 5000): Stream {
        val s = Stream(synchronized(this) { nextId++ }, onLine, onClose)
        streams[s.localId] = s
        send(OPEN, s.localId, 0, (service + "\u0000").toByteArray())
        if (!s.awaitOpen(timeoutMs)) {
            streams.remove(s.localId)
            throw IOException("ADB refused to start the command")
        }
        return s
    }

    override fun close() {
        if (closed) return
        closed = true
        try { sock.close() } catch (_: Exception) {}
        streams.values.forEach { it.onClosed() }
        streams.clear()
    }

    /** One open service. Lines it prints go to [onLine]; writes are queued and flow-controlled. */
    inner class Stream(val localId: Int, private val onLine: (String) -> Unit, private val onClose: () -> Unit) {
        @Volatile var remoteId = 0; private set
        @Volatile var isClosed = false; private set
        private val opened = CountDownLatch(1)
        private val queue = ArrayDeque<ByteArray>()
        private var canWrite = false
        private val text = StringBuilder()

        internal fun awaitOpen(ms: Long) = opened.await(ms, TimeUnit.MILLISECONDS) && remoteId != 0 && !isClosed

        @Synchronized internal fun onOkay(remote: Int) {
            if (remoteId == 0) {
                remoteId = remote
                opened.countDown()
            }
            canWrite = true
            flush()
        }

        internal fun onData(data: ByteArray) {
            text.append(String(data, Charsets.UTF_8))
            while (true) {
                val i = text.indexOf("\n")
                if (i < 0) break
                val line = text.substring(0, i).trimEnd('\r')
                text.delete(0, i + 1)
                onLine(line)
            }
        }

        internal fun onClosed() {
            if (isClosed) return
            isClosed = true
            opened.countDown()
            onClose()
        }

        @Synchronized fun write(data: ByteArray): Boolean {
            if (isClosed || closed) return false
            var i = 0
            while (i < data.size) {
                val n = minOf(maxData, data.size - i)
                queue.add(data.copyOfRange(i, i + n))
                i += n
            }
            return try {
                flush()
                true
            } catch (e: IOException) {
                close()
                false
            }
        }

        // The device acknowledges every packet with OKAY before it accepts the next one.
        private fun flush() {
            if (!canWrite || remoteId == 0 || queue.isEmpty()) return
            val out = ByteArrayOutputStream()
            while (queue.isNotEmpty() && out.size() + queue.peek()!!.size <= maxData) out.write(queue.poll()!!)
            canWrite = false
            send(WRTE, localId, remoteId, out.toByteArray())
        }

        fun close() {
            if (!isClosed && remoteId != 0 && !closed) {
                try { send(CLSE, localId, remoteId) } catch (_: Exception) {}
            }
            streams.remove(localId)
            onClosed()
        }
    }
}
