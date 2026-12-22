package com.omnipointer.app

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView

/** "Share → OmniPointer": files go to the computer the pointer was on last; text goes to the shared clipboard. */
class ShareActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var bar: ProgressBar
    @Volatile private var offer: String? = null
    @Volatile private var answered = false
    private val listener: (String, String, String, Float) -> Unit = { o, state, text, f ->
        if (o == offer) runOnUiThread { show(state, text, f) }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pad = (24 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(pad, pad, pad, pad) }
        root.addView(TextView(this).apply { text = "OmniPointer"; textSize = 20f; setTextColor(Color.WHITE) })
        status = TextView(this).apply { textSize = 15f; setPadding(0, pad / 2, 0, pad / 2) }
        root.addView(status)
        bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply { max = 100 }
        root.addView(bar)
        root.addView(Button(this).apply { text = "Close"; setOnClickListener { finish() } })
        setContentView(root)
        Transfers.listeners.add(listener)
        handle(intent)
    }

    /** Another share while this one is still open. */
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handle(intent)
    }

    private fun handle(intent: Intent) {
        offer = null
        answered = false
        bar.visibility = View.VISIBLE
        bar.progress = 0
        val uris = streams(intent)
        val text = intent.getStringExtra(Intent.EXTRA_TEXT)
        when {
            !OmniHub.connected -> done("Not connected to your hub. Open OmniPointer, press Connect, then share again.")
            uris.isNotEmpty() -> {
                val o = Transfers.share(this, uris)
                offer = o
                if (o == null) {
                    done("Nothing to send.")
                } else {
                    status.text = "Sending ${uris.size} file(s) to your computer…"
                    status.postDelayed({
                        if (offer == o && !answered) done("Your hub didn't answer. Update OmniPointer on the hub computer (0.2.7 or later).")
                    }, 15_000)
                }
            }
            text != null -> {
                done(if (ClipSync.copied(text)) "Copied: paste it with Ctrl+V on the computer the pointer is on."
                     else "Clipboard sharing is off (\"Share clipboard\" in the hub's layout page).")
                status.postDelayed({ if (offer == null) finish() }, 2500)
            }
            else -> done("Nothing to send.")
        }
    }

    override fun onDestroy() {
        Transfers.listeners.remove(listener)
        super.onDestroy()
    }

    private fun show(state: String, text: String, f: Float) {
        answered = true
        status.text = text
        bar.progress = (f * 100).toInt()
        if (state == "done") status.postDelayed({ finish() }, 2000)
    }

    private fun done(text: String) {
        status.text = text
        bar.visibility = View.GONE
    }

    @Suppress("DEPRECATION")
    private fun streams(intent: Intent): List<Uri> = when (intent.action) {
        Intent.ACTION_SEND -> listOfNotNull(
            if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
            else intent.getParcelableExtra(Intent.EXTRA_STREAM))
        Intent.ACTION_SEND_MULTIPLE ->
            (if (Build.VERSION.SDK_INT >= 33) intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
            else intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM)) ?: emptyList()
        else -> emptyList()
    }
}
