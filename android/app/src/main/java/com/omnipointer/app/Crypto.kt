package com.omnipointer.app

import org.json.JSONObject
import java.io.DataInputStream
import java.io.IOException
import java.io.OutputStream
import java.net.Socket
import java.nio.ByteBuffer
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

/** Mirror of omnipointer/crypto.py — keep both in sync. */
object Crypto {
    private val MAGIC = "OMP1".toByteArray()
    private const val ITERATIONS = 200_000
    private const val MAX_FRAME = 1 shl 20

    fun normalize(code: String): String = code.uppercase().filter { it in 'A'..'Z' || it in '0'..'9' }

    fun master(code: String): ByteArray {
        val norm = normalize(code)
        require(norm.length >= 6) { "Group ID must contain at least 6 letters/digits" }
        val spec = PBEKeySpec(norm.toCharArray(), "omnipointer/v1".toByteArray(), ITERATIONS, 256)
        return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
    }

    fun hmac(key: ByteArray, vararg parts: ByteArray): ByteArray {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(key, "HmacSHA256"))
        parts.forEach { mac.update(it) }
        return mac.doFinal()
    }

    fun groupTag(master: ByteArray): String =
        hmac(master, "discovery".toByteArray()).joinToString("") { "%02x".format(it) }.substring(0, 16)

    fun clientHandshake(socket: Socket, master: ByteArray): SecureChannel {
        val out = socket.getOutputStream()
        val input = DataInputStream(socket.getInputStream())
        val cn = ByteArray(16).also { SecureRandom().nextBytes(it) }
        out.write(MAGIC + cn)
        out.flush()
        val reply = ByteArray(20)
        input.readFully(reply)
        if (!reply.copyOfRange(0, 4).contentEquals(MAGIC)) throw IOException("not an OmniPointer hub")
        val sn = reply.copyOfRange(4, 20)
        val c2s = hmac(master, "c2s".toByteArray(), cn, sn)
        val s2c = hmac(master, "s2c".toByteArray(), cn, sn)
        return SecureChannel(input, out, c2s, s2c)
    }

    class SecureChannel(
        private val input: DataInputStream,
        private val output: OutputStream,
        sendKey: ByteArray,
        recvKey: ByteArray,
    ) {
        private val sendSpec = SecretKeySpec(sendKey, "AES")
        private val recvSpec = SecretKeySpec(recvKey, "AES")
        private var sendCtr = 0L
        private var recvCtr = 0L

        private fun nonce(ctr: Long): ByteArray = ByteBuffer.allocate(12).putInt(0).putLong(ctr).array()

        @Synchronized
        fun send(obj: JSONObject) {
            val c = Cipher.getInstance("AES/GCM/NoPadding")
            c.init(Cipher.ENCRYPT_MODE, sendSpec, GCMParameterSpec(128, nonce(sendCtr++)))
            val ct = c.doFinal(obj.toString().toByteArray())
            output.write(ByteBuffer.allocate(4).putInt(ct.size).array() + ct)
            output.flush()
        }

        fun recv(): JSONObject {
            val n = input.readInt()
            if (n < 0 || n > MAX_FRAME) throw IOException("bad frame")
            val ct = ByteArray(n)
            input.readFully(ct)
            val c = Cipher.getInstance("AES/GCM/NoPadding")
            c.init(Cipher.DECRYPT_MODE, recvSpec, GCMParameterSpec(128, nonce(recvCtr++)))
            return JSONObject(String(c.doFinal(ct)))
        }
    }
}
