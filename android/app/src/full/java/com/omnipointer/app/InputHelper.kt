package com.omnipointer.app

import android.graphics.Bitmap
import android.os.SystemClock
import android.view.InputDevice
import android.view.InputEvent
import android.view.KeyCharacterMap
import android.view.KeyEvent
import android.view.MotionEvent
import java.io.BufferedReader
import java.io.ByteArrayOutputStream
import java.io.InputStreamReader
import java.util.Base64
import java.util.concurrent.Executors

/**
 * Real key and scroll events for TVs, where an accessibility service can only move focus around.
 *
 * The app starts this through the device's own ADB, so it runs as the "shell" user, which may inject
 * input (like scrcpy): `app_process /system/bin com.omnipointer.app.InputHelper`. One command per line
 * on stdin:
 *   k <down 0|1> <keycode> <metaState>   key event
 *   w <x> <y> <vscroll> <hscroll>          mouse wheel at a point
 *   s <width>                              screen preview, answered with "shot <base64 jpeg>"
 * It prints "ready" once it can inject, and exits when stdin closes (the app went away).
 */
object InputHelper {
    private val out = System.out
    private val shots = Executors.newSingleThreadExecutor()

    private fun say(line: String) = synchronized(out) {
        out.println(line)
        out.flush()
    }

    @JvmStatic
    fun main(args: Array<String>) {
        val inject = try {
            injector()
        } catch (e: Throwable) {
            say("error ${e.javaClass.simpleName}: ${e.message}")
            return
        }
        say("ready")
        val downAt = HashMap<Int, Long>()
        val repeats = HashMap<Int, Int>()
        val input = BufferedReader(InputStreamReader(System.`in`))
        while (true) {
            val p = (input.readLine() ?: break).trim().split(' ')
            try {
                when (p[0]) {
                    "k" -> {
                        val down = p[1] == "1"
                        val code = p[2].toInt()
                        val now = SystemClock.uptimeMillis()
                        val first = downAt[code]
                        val repeat = if (down && first != null) (repeats[code] ?: 0) + 1 else 0
                        if (down) {
                            downAt[code] = first ?: now
                            repeats[code] = repeat
                        } else {
                            repeats.remove(code)
                        }
                        val since = (if (down) downAt[code] else downAt.remove(code)) ?: now
                        inject(KeyEvent(since, now, if (down) KeyEvent.ACTION_DOWN else KeyEvent.ACTION_UP, code,
                            repeat, p[3].toInt(), KeyCharacterMap.VIRTUAL_KEYBOARD, 0, 0, InputDevice.SOURCE_KEYBOARD))
                    }
                    "w" -> {
                        val props = arrayOf(MotionEvent.PointerProperties().apply { toolType = MotionEvent.TOOL_TYPE_MOUSE })
                        val coords = arrayOf(MotionEvent.PointerCoords().apply {
                            x = p[1].toFloat(); y = p[2].toFloat()
                            setAxisValue(MotionEvent.AXIS_VSCROLL, p[3].toFloat())
                            setAxisValue(MotionEvent.AXIS_HSCROLL, p[4].toFloat())
                        })
                        val now = SystemClock.uptimeMillis()
                        val ev = MotionEvent.obtain(now, now, MotionEvent.ACTION_SCROLL, 1, props, coords, 0, 0,
                            1f, 1f, 0, 0, InputDevice.SOURCE_MOUSE, 0)
                        inject(ev)
                        ev.recycle()
                    }
                    "s" -> {
                        val width = p[1].toInt()
                        shots.execute {
                            try {
                                say("shot " + screenshot(width))
                            } catch (e: Exception) {
                                say("error screenshot: ${e.message}")
                            }
                        }
                    }
                    "q" -> break
                }
            } catch (e: Exception) {
                say("error ${e.javaClass.simpleName}: ${e.message}")
            }
        }
        shots.shutdown()
        shots.awaitTermination(5, java.util.concurrent.TimeUnit.SECONDS)   // finish a screenshot in progress
        System.exit(0)
    }

    private fun injector(): (InputEvent) -> Unit {
        val cls = try {
            Class.forName("android.hardware.input.InputManagerGlobal")   // Android 14+
        } catch (_: ClassNotFoundException) {
            Class.forName("android.hardware.input.InputManager")
        }
        val manager = cls.getMethod("getInstance").invoke(null)
        val method = cls.getMethod("injectInputEvent", InputEvent::class.java, Int::class.javaPrimitiveType)
        return { ev ->   // 0: INJECT_INPUT_EVENT_MODE_ASYNC
            if (method.invoke(manager, ev, 0) == false) say("error input refused: $ev")
        }
    }

    /** A small JPEG of the screen from raw `screencap` pixels, sampled down to [maxW] pixels wide. */
    private fun screenshot(maxW: Int): String {
        val proc = ProcessBuilder("screencap").start()
        val raw = proc.inputStream.readBytes()
        proc.waitFor()
        val b = java.nio.ByteBuffer.wrap(raw).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        val w = b.int
        val h = b.int
        val format = b.int
        if (format !in listOf(1, 2, 5) || w <= 0 || h <= 0) throw IllegalStateException("pixel format $format")
        val header = raw.size - w * h * 4   // 12 or 16 bytes, depending on the Android version
        if (header !in 12..16) throw IllegalStateException("unexpected screencap size")
        val tw = minOf(maxW, w).coerceAtLeast(1)
        val th = maxOf(1, h * tw / w)
        val px = IntArray(tw * th)
        for (ty in 0 until th) {
            val row = header + (ty * h / th) * w * 4
            for (tx in 0 until tw) {
                val i = row + (tx * w / tw) * 4
                val r = raw[if (format == 5) i + 2 else i].toInt() and 255
                val g = raw[i + 1].toInt() and 255
                val bl = raw[if (format == 5) i else i + 2].toInt() and 255
                px[ty * tw + tx] = (0xFF shl 24) or (r shl 16) or (g shl 8) or bl
            }
        }
        val jpg = ByteArrayOutputStream()
        Bitmap.createBitmap(px, tw, th, Bitmap.Config.ARGB_8888).compress(Bitmap.CompressFormat.JPEG, 70, jpg)
        return Base64.getEncoder().encodeToString(jpg.toByteArray())
    }
}
