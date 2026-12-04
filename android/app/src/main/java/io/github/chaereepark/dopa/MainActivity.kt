package io.github.chaereepark.dopa

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

/** The desktop app's page in a WebView; the Python server (dopa.mobile) runs inside this process. */
class MainActivity : Activity() {
    private lateinit var web: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, req: WebResourceRequest): Boolean {
                if (req.url.host == "127.0.0.1") return false
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, req.url))  // GitHub, Jira...: the browser
                } catch (_: ActivityNotFoundException) {
                }
                return true
            }
        }
        setContentView(web)
        Thread {  // the server may be gone (process restarted): start() is idempotent and hands out a fresh nonce
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
            val url = Python.getInstance().getModule("dopa.mobile")
                .callAttr("start", filesDir.absolutePath).toString()
            runOnUiThread { web.loadUrl(url) }
        }.start()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (web.canGoBack()) web.goBack() else super.onBackPressed()
    }
}
