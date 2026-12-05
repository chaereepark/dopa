package io.github.chaereepark.dopa

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.WindowInsets
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.window.OnBackInvokedDispatcher
import android.widget.FrameLayout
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
                openOutside(req.url)
                return true
            }
        }
        // Android 15+ draws edge to edge, and a WebView ignores its own padding: a frame around it keeps the page
        // clear of the status bar, the camera cutout, the navigation bar and the keyboard.
        val root = FrameLayout(this)
        root.setBackgroundColor(resources.getColor(R.color.bg, theme))
        root.addView(web, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        if (Build.VERSION.SDK_INT >= 30) {
            root.setOnApplyWindowInsetsListener { v, insets ->
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout())
                v.setPadding(b.left, b.top, b.right, b.bottom)
                WindowInsets.CONSUMED
            }
        }
        setContentView(root)
        // Android 13+: the back gesture (predictive back; onBackPressed is no longer called with targetSdk 36)
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) { back() }
        }
        Thread {  // the server may be gone (process restarted): start() is idempotent and hands out a fresh nonce
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
            val url = Python.getInstance().getModule("dopa.mobile")
                .callAttr("start", filesDir.absolutePath).toString()
            runOnUiThread { web.loadUrl(url) }
        }.start()
    }

    /** Slack, GitHub, Jira, Gmail...: their app when one handles the link, else the browser. */
    private fun openOutside(url: Uri) {
        val view = Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE)
        val tries = mutableListOf<Intent>()
        if (Build.VERSION.SDK_INT >= 30) tries += Intent(view).addFlags(Intent.FLAG_ACTIVITY_REQUIRE_NON_BROWSER)
        if (url.host == "mail.google.com") tries += Intent(view).setPackage("com.google.android.gm")
        tries += view
        for (i in tries) {
            try {
                startActivity(i)
                return
            } catch (_: ActivityNotFoundException) {
            }
        }
    }

    /** The page closes its open sheet or goes to the previous page; when it has nothing left, leave (server stays warm). */
    private fun back() {
        web.evaluateJavascript("typeof dopaBack == 'function' && dopaBack()") { handled ->
            if (handled != "true") moveTaskToBack(true)
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {  // Android 12 and older
        back()
    }
}
