package com.omnipointer.app

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.DataInputStream
import java.io.File
import java.io.OutputStream
import java.net.ServerSocket
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.file.Files
import java.security.KeyFactory
import java.security.Signature
import java.security.interfaces.RSAPrivateCrtKey
import java.security.interfaces.RSAPublicKey
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.RSAPublicKeySpec
import java.util.Base64
import java.util.Collections
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

class AdbLinkTest {
    private class Packet(val cmd: Int, val arg0: Int, val arg1: Int, val data: ByteArray)

    private fun DataInputStream.packet(): Packet {
        val hdr = ByteArray(24).also { readFully(it) }
        val b = ByteBuffer.wrap(hdr).order(ByteOrder.LITTLE_ENDIAN)
        val cmd = b.int
        val arg0 = b.int
        val arg1 = b.int
        val data = ByteArray(b.int)
        val check = b.int
        assertEquals(cmd.inv(), b.int)
        readFully(data)
        assertEquals(data.sumOf { it.toInt() and 0xFF }, check)
        return Packet(cmd, arg0, arg1, data)
    }

    private fun OutputStream.packet(cmd: Int, arg0: Int, arg1: Int, data: ByteArray = ByteArray(0)) {
        write(ByteBuffer.allocate(24).order(ByteOrder.LITTLE_ENDIAN).putInt(cmd).putInt(arg0).putInt(arg1)
            .putInt(data.size).putInt(data.sumOf { it.toInt() and 0xFF }).putInt(cmd.inv()).array())
        write(data)
        flush()
    }

    /** The public key has to be exactly what adb itself writes to ~/.android/adbkey.pub. */
    @Test
    fun publicKeyMatchesAdbsOwnFormat() {
        val dir = File(System.getProperty("user.home"), ".android")
        val pem = File(dir, "adbkey")
        val pub = File(dir, "adbkey.pub")
        assumeTrue("needs adb's key on this computer", pem.exists() && pub.exists())
        val der = Base64.getMimeDecoder().decode(pem.readText().replace(Regex("-----[A-Z ]+-----"), ""))
        val kf = KeyFactory.getInstance("RSA")
        val priv = kf.generatePrivate(PKCS8EncodedKeySpec(der)) as RSAPrivateCrtKey
        val public = kf.generatePublic(RSAPublicKeySpec(priv.modulus, priv.publicExponent)) as RSAPublicKey
        val ours = String(AdbKey(priv, public).adbPublicKey("x")).substringBefore(' ')
        assertEquals(pub.readText().substringBefore(' ').trim(), ours)
    }

    /** Against a fake adbd: signature check, first-time approval, then a shell command's output and input. */
    @Test
    fun authenticatesAndTalksToAShellCommand() {
        val key = AdbKey.loadOrCreate(Files.createTempDirectory("adbkey").toFile())
        val server = ServerSocket(0)
        val seen = Collections.synchronizedList(mutableListOf<String>())
        val token = ByteArray(20) { it.toByte() }
        val device = thread {
            server.accept().use { s ->
                val inp = DataInputStream(s.getInputStream())
                val out = s.getOutputStream()
                val hello = inp.packet()
                seen.add("connect ${hello.cmd == AdbLink.CNXN}")
                out.packet(AdbLink.AUTH, AdbLink.AUTH_TOKEN, 0, token)
                val sig = inp.packet()
                val verify = Signature.getInstance("NONEwithRSA").apply {
                    initVerify(key.public)
                    update(byteArrayOf(0x30, 0x21, 0x30, 0x09, 0x06, 0x05, 0x2b, 0x0e, 0x03, 0x02, 0x1a, 0x05, 0x00, 0x04, 0x14))
                    update(token)
                }
                seen.add("signature ${sig.arg0 == AdbLink.AUTH_SIGNATURE && verify.verify(sig.data)}")
                out.packet(AdbLink.AUTH, AdbLink.AUTH_TOKEN, 0, token)   // an unknown key: ask for it
                val pk = inp.packet()
                seen.add("public key ${pk.arg0 == AdbLink.AUTH_RSAPUBLICKEY && pk.data.contentEquals(key.adbPublicKey("test"))}")
                out.packet(AdbLink.CNXN, AdbLink.VERSION, 4096, "device::\u0000".toByteArray())
                val open = inp.packet()
                seen.add(String(open.data))
                out.packet(AdbLink.OKAY, 77, open.arg0)
                out.packet(AdbLink.WRTE, 77, open.arg0, "ready\nhel".toByteArray())
                seen.add("ack ${inp.packet().cmd == AdbLink.OKAY}")
                out.packet(AdbLink.WRTE, 77, open.arg0, "lo\n".toByteArray())
                seen.add("ack ${inp.packet().cmd == AdbLink.OKAY}")
                val w = inp.packet()
                seen.add("stdin ${String(w.data)}")
                out.packet(AdbLink.OKAY, 77, open.arg0)
                out.packet(AdbLink.CLSE, 77, open.arg0)
                inp.read()   // until the client hangs up
            }
        }
        var prompted = false
        val link = AdbLink.connect("127.0.0.1", server.localPort, key, "test", 5000) { prompted = true }
        val lines = LinkedBlockingQueue<String>()
        val closed = LinkedBlockingQueue<Boolean>()
        val stream = link.open("shell:helper", onLine = { lines.add(it) }, onClose = { closed.add(true) })
        assertEquals("ready", lines.poll(5, TimeUnit.SECONDS))
        assertEquals("hello", lines.poll(5, TimeUnit.SECONDS))
        assertTrue(stream.write("k 1 19 0\n".toByteArray()))
        assertEquals(true, closed.poll(5, TimeUnit.SECONDS))
        link.close()
        device.join(5000)
        assertTrue(prompted)
        assertEquals(listOf("connect true", "signature true", "public key true", "shell:helper\u0000",
            "ack true", "ack true", "stdin k 1 19 0\n"), seen.toList())
    }

    @Test
    fun savedKeyIsReused() {
        val dir = Files.createTempDirectory("adbkey").toFile()
        assertArrayEquals(AdbKey.loadOrCreate(dir).adbPublicKey("a"), AdbKey.loadOrCreate(dir).adbPublicKey("a"))
    }
}
