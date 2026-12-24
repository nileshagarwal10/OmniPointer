package com.omnipointer.app

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.provider.Settings
import android.widget.ScrollView
import android.widget.TextView

/**
 * The prominent disclosure Google Play requires before an app that isn't an accessibility tool asks for the
 * AccessibilityService API: what the service accesses and how that's used, shown in the app (not just in Settings or
 * a privacy policy), on its own, with an explicit Agree. Declining leaves the service off, and the next "Enable"
 * shows it again. https://support.google.com/googleplay/android-developer/answer/10964491
 *
 * Keep [TEXT] true to what OmniAccessibilityService does; a change in what it accesses means updating the text and
 * the Play Console declaration.
 */
object AccessibilityConsent {
    const val TITLE = "Let OmniPointer use the accessibility service?"

    const val TEXT =
        "OmniPointer uses Android's AccessibilityService API so that the mouse and keyboard you share from your own " +
            "computer work on this device.\n\n" +
            "With the service turned on, OmniPointer:\n" +
            "• shows a pointer, and taps, swipes, scrolls and presses Back, Home or Recents where you point;\n" +
            "• types the keys you press into the text field that has focus, reading that field's text and selection " +
            "so that it can edit them;\n" +
            "• when you press Ctrl+C and clipboard sharing is on, sends the selected text to your other devices so " +
            "you can paste it there (never from password fields);\n" +
            "• takes a small, low-resolution picture of this screen when the layout page on your computer shows a " +
            "preview of this device.\n\n" +
            "It does this only for your own devices: the ones in your OmniPointer group, which know your Group ID. " +
            "Everything goes directly between your devices over your network, encrypted. Nothing is sent to us or to " +
            "anyone else, and nothing from your screen is stored.\n\n" +
            "You can turn the service off at any time in Settings → Accessibility → OmniPointer."

    /** Shows the disclosure. Agree records the consent and opens Settings → Accessibility; No thanks doesn't. */
    fun ask(activity: Activity, onDeclined: () -> Unit = {}) {
        val builder = AlertDialog.Builder(activity)
        val ctx = builder.context
        val pad = (22 * ctx.resources.displayMetrics.density).toInt()
        val body = TextView(ctx).apply {
            text = TEXT
            textSize = 15f
            setLineSpacing(0f, 1.15f)
            setPadding(pad, pad / 3, pad, pad / 3)
        }
        builder.setTitle(TITLE)
            .setView(ScrollView(ctx).apply { addView(body) })
            .setCancelable(false)
            .setPositiveButton("Agree") { _, _ ->
                Prefs.setA11yConsent(activity, true)
                activity.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
            .setNegativeButton("No thanks") { _, _ ->
                Prefs.setA11yConsent(activity, false)
                onDeclined()
            }
            .show()
    }
}
