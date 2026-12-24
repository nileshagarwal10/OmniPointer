package com.omnipointer.app

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var a11y: TextView
    private lateinit var setupHelp: TextView
    private lateinit var disconnect: Button
    private var keys: TextView? = null
    private var keysButton: Button? = null
    private val tv by lazy { packageManager.hasSystemFeature("android.software.leanback") }
    private val listener: (String, Boolean) -> Unit = { text, ok -> render(text, ok) }
    private val keysListener: () -> Unit = { renderKeys() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pad = (20 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
            setBackgroundColor(Color.parseColor("#0D1117"))
        }
        fun label(text: String, size: Float = 14f, bold: Boolean = false, color: String = "#8B949E") =
            TextView(this).apply {
                this.text = text; textSize = size; setTextColor(Color.parseColor(color))
                if (bold) typeface = Typeface.DEFAULT_BOLD
                setPadding(0, pad / 3, 0, pad / 6)
            }
        fun field(hint: String, value: String, caps: Boolean = false) = EditText(this).apply {
            this.hint = hint; setText(value); setSingleLine()
            setTextColor(Color.WHITE); setHintTextColor(Color.GRAY)
            inputType = if (caps) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
                else InputType.TYPE_CLASS_TEXT
        }

        root.addView(LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            val side = (44 * resources.displayMetrics.density).toInt()
            addView(ImageView(this@MainActivity).apply { setImageResource(R.mipmap.ic_launcher) },
                LinearLayout.LayoutParams(side, side).apply { marginEnd = pad / 2 })
            addView(label("OmniPointer", 26f, true, "#E6EDF3"))
        })
        root.addView(label("Share one mouse & keyboard across your computers, phone and TV."))
        root.addView(label("Group ID (shown by the hub)", bold = true, color = "#E6EDF3"))
        val code = field("ABCDE-FGHJK", Prefs.code(this), caps = true)
        root.addView(code)
        root.addView(label("Hub IP (optional – leave empty to auto-discover)", bold = true, color = "#E6EDF3"))
        val host = field("192.168.1.20", Prefs.host(this))
        root.addView(host)
        root.addView(label("This device's name", bold = true, color = "#E6EDF3"))
        val name = field("Pixel", Prefs.name(this))
        root.addView(name)

        val buttons = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        buttons.addView(Button(this).apply {
            text = "Connect"
            setOnClickListener {
                Prefs.save(this@MainActivity, code.text.toString().trim(), host.text.toString().trim(),
                    name.text.toString().trim().ifEmpty { android.os.Build.MODEL })
                OmniHub.connect(this@MainActivity)
                render(OmniHub.status, OmniHub.connected)
            }
        })
        disconnect = Button(this).apply {
            text = "Disconnect"
            setOnClickListener {
                OmniHub.disconnect(this@MainActivity)
                render(OmniHub.status, OmniHub.connected)
            }
        }
        buttons.addView(disconnect)
        root.addView(buttons)
        status = label(OmniHub.status, 15f, true, "#D29922")
        root.addView(status)

        a11y = label("")
        root.addView(a11y)
        if (tv) {
            keys = label("")
            root.addView(keys)
            keysButton = Button(this).apply {
                text = "Enable all keyboard keys"
                setOnClickListener { KeyInjector.start(this@MainActivity, asked = true) }
            }
            root.addView(keysButton)
        }
        if (!tv) {
            root.addView(Button(this).apply {
                text = "Enable cursor & input (Accessibility)"
                setOnClickListener { askConsent() }
            })
        }
        setupHelp = label("", 15f, false, "#E6EDF3")
        root.addView(setupHelp)
        // Only APKs from outside an app store get Android 13's "Restricted setting"; installs from Google Play don't.
        if (!tv && !Distribution.PLAY && android.os.Build.VERSION.SDK_INT >= 33) {
            root.addView(label("Android 13+: if the OmniPointer switch is greyed out (\"Restricted setting\"), " +
                "open App info → ⋮ (top-right) → Allow restricted settings, then come back and enable it."))
            root.addView(Button(this).apply {
                text = "Allow restricted settings (App info)"
                setOnClickListener {
                    startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        android.net.Uri.fromParts("package", packageName, null)))
                }
            })
        }
        if (!tv) {
            root.addView(Button(this).apply {
                text = "Use this phone as trackpad & keyboard"
                setOnClickListener { startActivity(Intent(this@MainActivity, TrackpadActivity::class.java)) }
            })
        }
        root.addView(label(
            "How it works\n" +
                "1. On a Windows/Mac run:  omnipointer host  — it shows a Group ID and opens the layout page.\n" +
                "2. Enter the Group ID here and tap Connect (same Wi-Fi).\n" +
                "3. Enable the OmniPointer accessibility service so the shared mouse can tap, scroll and type here.\n" +
                "4. Drag this screen next to your computer's screen in the layout page, then move the mouse across.\n\n" +
                "Mouse: left click = tap, hold = long-press, drag = swipe, wheel = scroll, right click = Back, middle = Home.\n" +
                "Keys: type into text fields, arrows move focus (TV), Esc = Back, media/volume keys work.\n" +
                "Copy & paste: copy on one device, move the pointer here, paste. Share → OmniPointer sends files to your computer; files sent here go to Download/OmniPointer.\n" +
                "TV: after \"Enable all keyboard keys\", every key works like a USB keyboard (arrows, Enter = OK, Esc = Back, Menu)."
        ))
        root.addView(Button(this).apply {
            text = "Privacy policy"
            setOnClickListener {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(PRIVACY_URL)))
                } catch (_: android.content.ActivityNotFoundException) {
                    android.widget.Toast.makeText(this@MainActivity, PRIVACY_URL, android.widget.Toast.LENGTH_LONG).show()
                }
            }
        })
        setContentView(ScrollView(this).apply {
            addView(root, MATCH_PARENT, WRAP_CONTENT)
            setBackgroundColor(Color.parseColor("#0D1117"))
            padForSystemBars()
        })
        root.gravity = Gravity.START
        OmniHub.connectIfConfigured(this)
        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIntent(intent)
    }

    /**
     * setup-android.ps1 opens the app with enable_keys=true while the user is at the TV. The accessibility service
     * opens it with ask_consent=true when it was turned on in Settings without the disclosure (Google Play build).
     */
    private fun handleIntent(intent: Intent?) {
        if (tv && intent?.getBooleanExtra("enable_keys", false) == true) KeyInjector.start(this, asked = true)
        if (intent?.getBooleanExtra(EXTRA_ASK_CONSENT, false) == true) {
            intent.removeExtra(EXTRA_ASK_CONSENT)
            askConsent()
        }
    }

    /** The disclosure first; Settings → Accessibility only after the user agrees. */
    private fun askConsent() {
        AccessibilityConsent.ask(this) {
            // Google Play build: declining also withdraws an earlier consent, so a running service stops
            if (Distribution.PLAY) OmniHub.service?.disableSelf()
            android.widget.Toast.makeText(this, "The accessibility service stays off, so your shared mouse can't " +
                "control this device. You can still use it as a trackpad and share files.",
                android.widget.Toast.LENGTH_LONG).show()
        }
    }

    override fun onResume() {
        super.onResume()
        OmniHub.listeners.add(listener)
        KeyInjector.listeners.add(keysListener)
        if (OmniHub.service == null && A11y.ensureEnabled(this)) {
            // switched on via the ADB-granted permission; the system binds the service in a moment
            setupHelp.postDelayed({ render(OmniHub.status, OmniHub.connected) }, 1500)
        }
        render(OmniHub.status, OmniHub.connected)
    }

    override fun onPause() {
        OmniHub.listeners.remove(listener)
        KeyInjector.listeners.remove(keysListener)
        super.onPause()
    }

    private fun render(text: String, ok: Boolean) {
        status.text = text
        status.setTextColor(Color.parseColor(if (ok) "#3FB950" else "#D29922"))
        disconnect.isEnabled = OmniHub.active
        val on = OmniHub.service != null
        a11y.text = if (on) "Accessibility service: ON — cursor and input enabled."
            else "Accessibility service: OFF — this screen can't receive the shared mouse yet."
        a11y.setTextColor(Color.parseColor(if (on) "#3FB950" else "#F85149"))
        setupHelp.visibility = if (on) View.GONE else View.VISIBLE
        if (!on) setupHelp.text = setupText()
        renderKeys()
    }

    private fun renderKeys() {
        val label = keys ?: return
        val s = KeyInjector.state
        label.text = when (s) {
            KeyInjector.State.READY -> "Keyboard: all keys work (arrows, Enter = OK, Esc = Back, typing everywhere)." +
                if (KeyInjector.viaHub) " Fire OS blocks this on the TV itself, so your hub sends them over Wi-Fi." else ""
            KeyInjector.State.STARTING -> "Keyboard: starting…"
            KeyInjector.State.ASKING -> "Keyboard: ${KeyInjector.detail}"
            KeyInjector.State.FAILED -> "Keyboard: basic (text boxes only). ${KeyInjector.detail}"
            KeyInjector.State.OFF -> "Keyboard: basic (text boxes only). Select \"Enable all keyboard keys\", then " +
                "choose OK when the TV asks \"Allow USB debugging?\" (tick \"Always allow\")."
        }
        label.setTextColor(Color.parseColor(if (s == KeyInjector.State.READY) "#3FB950" else "#D29922"))
        keysButton?.visibility = if (s == KeyInjector.State.READY) View.GONE else View.VISIBLE
    }

    private fun setupText(): String {
        val ip = A11y.ipAddress(this) ?: "(this device's IP address)"
        return if (tv) {
            "Fire TV can't switch on accessibility services for other apps in its Settings, so do this once " +
                "from a computer on the same Wi-Fi:\n" +
                "1. Here: Settings → My Fire TV → Developer options → ADB debugging → ON.\n" +
                "   (No Developer options? Settings → My Fire TV → About → select the device name 7 times.)\n" +
                "2. On the computer, open the OmniPointer app → Add a phone or TV → Fire TV or Android TV.\n" +
                "3. Enter this TV's address:  $ip\n" +
                "4. Choose Allow when this TV asks \"Allow USB debugging?\".\n" +
                "OmniPointer then turns itself on and joins your group, also after restarts and updates."
        } else if (Distribution.PLAY) {
            "Tap \"Enable cursor & input (Accessibility)\", read what the service does and agree, then turn on " +
                "OmniPointer in the list (it may be under \"Installed apps\" or \"Downloaded apps\") and come back here."
        } else {
            "Can't switch it on (blocked or greyed out)? Set it up from your computer instead: open the OmniPointer " +
                "app there → Add a phone or TV → Android phone or tablet, and follow the steps (Wireless " +
                "debugging or a USB cable).\nWi-Fi address of this phone: $ip"
        }
    }

    companion object {
        const val EXTRA_ASK_CONSENT = "ask_consent"
        const val PRIVACY_URL = "https://omnipointer.mlife.ai/privacy.html"
    }
}
