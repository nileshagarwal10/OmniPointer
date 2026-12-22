package com.omnipointer.app

import android.app.Activity
import android.content.Intent
import android.os.Bundle

/**
 * Opened over ADB by the desktop app's "Add a phone or TV" (`am start … --es code … --es host …`): saves the
 * group's details and connects, so nothing has to be typed on the device. Only callers holding
 * WRITE_SECURE_SETTINGS may start it (the manifest says so): the ADB shell has it, other apps can't get it,
 * so no app can quietly point OmniPointer at someone else's hub.
 */
class SetupActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val code = intent.getStringExtra("code")?.trim().orEmpty()
        if (Crypto.normalize(code).length >= 6) {
            val host = intent.getStringExtra("host")?.trim() ?: Prefs.host(this)   // "" = find the hub on the Wi-Fi
            val name = intent.getStringExtra("name")?.trim()?.takeIf { it.isNotEmpty() } ?: Prefs.name(this)
            Prefs.save(this, code, host, name)
            OmniHub.connect(this)
        }
        startActivity(Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra("enable_keys", intent.getBooleanExtra("enable_keys", false)))
        finish()
    }
}
