package com.omnipointer.app

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import org.json.JSONObject

/**
 * Copy & paste with the other devices. The hub hands over the latest copied text when the pointer arrives
 * here, and text copied here goes to the hub, which hands it to the next device the pointer visits.
 */
object ClipSync {
    private const val MAX = 900_000   // the hub's limit too (agent.CLIP_JSON_MAX)
    private const val ECHO_MS = 2_000L
    private val main = Handler(Looper.getMainLooper())
    // Text this device just sent or was given: the clipboard reporting it again right after isn't a new copy.
    private var echo: String? = null
    private var echoAt = 0L
    /** The hub's "Share clipboard" option; nothing copied here leaves the device while it's off. */
    @Volatile var enabled = false
    private var watching = false

    /**
     * Watches the clipboard. Fire OS / Android 9 reports every copy; Android 10+ only tells apps in the
     * foreground, so on phones text copied with OmniPointer's Ctrl+C / Ctrl+X goes through [copied].
     */
    fun watch(ctx: Context) {
        val app = ctx.applicationContext
        if (watching) return
        watching = true
        val cm = app.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.addPrimaryClipChangedListener {
            val text = try {
                // Password managers mark what they copy as sensitive (Android 13+): never shared.
                if (cm.primaryClipDescription?.extras?.getBoolean("android.content.extra.IS_SENSITIVE") == true) null
                else cm.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(app)?.toString()
            } catch (e: Exception) {
                null
            }
            if (text != null) copied(text)
        }
    }

    /** Text copied (or shared) on this device. */
    fun copied(text: String): Boolean {
        if (!enabled || text.isEmpty() || text.length > MAX || jsonSize(text) > MAX) return false
        if (isEcho(text)) return true
        OmniHub.send(JSONObject().put("t", "clip").put("text", text))
        return true
    }

    /** Whether [text] is what this device just sent or was given; remembers it otherwise. */
    @Synchronized
    private fun isEcho(text: String): Boolean {
        val now = SystemClock.elapsedRealtime()
        if (text == echo && now - echoAt < ECHO_MS) return true
        echo = text
        echoAt = now
        return false
    }

    /**
     * The most bytes [text] takes as a JSON string, here (org.json escapes '/') or re-sent by the hub (which
     * writes non-ASCII as \uXXXX). A message is at most 1 MB.
     */
    private fun jsonSize(text: String): Long = text.sumOf { c ->
        when {
            c == '"' || c == '\\' || c == '/' || c == '\b' || c == '\u000C' || c == '\n' || c == '\r' || c == '\t' -> 2L
            c.code < 0x20 || c.code >= 0x7F -> 6L
            else -> 1L
        }
    }

    /** The latest text copied on another device: the pointer just arrived here. */
    fun fromHub(ctx: Context, text: String) {
        if (text.isEmpty()) return
        synchronized(this) {
            echo = text
            echoAt = SystemClock.elapsedRealtime()
        }
        main.post {
            try {
                val cm = ctx.applicationContext.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("OmniPointer", text))
            } catch (e: Exception) {
                Log.w("OmniPointer", "can't set the clipboard", e)
            }
        }
    }
}
