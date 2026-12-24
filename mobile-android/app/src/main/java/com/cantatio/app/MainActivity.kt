package com.cantatio.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.DownloadManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.view.Gravity
import android.view.View
import android.webkit.DownloadListener
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity

class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private lateinit var connectPane: LinearLayout
    private lateinit var urlInput: EditText
    private lateinit var errorLabel: TextView
    private var filePathCallback: ValueCallback<Array<Uri>>? = null

    private val prefs by lazy { getSharedPreferences("cantatio_mobile", Context.MODE_PRIVATE) }

    private val fileChooserLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            val cb = filePathCallback
            filePathCallback = null
            if (cb == null) return@registerForActivityResult
            if (result.resultCode == Activity.RESULT_OK && result.data != null) {
                val data = result.data!!
                val uris = WebChromeClient.FileChooserParams.parseResult(result.resultCode, data)
                    ?: data.data?.let { arrayOf(it) }
                cb.onReceiveValue(uris)
            } else {
                cb.onReceiveValue(null)
            }
        }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#0c101d"))
        }

        webView = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0c101d"))
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                databaseEnabled = true
                allowFileAccess = true
                allowContentAccess = true
                mediaPlaybackRequiresUserGesture = false
                mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
                loadWithOverviewMode = true
                useWideViewPort = true
                builtInZoomControls = false
                displayZoomControls = false
            }

            webViewClient = object : WebViewClient() {
                override fun onReceivedError(
                    view: WebView?,
                    request: WebResourceRequest?,
                    error: WebResourceError?
                ) {
                    if (request?.isForMainFrame == true) {
                        showConnectPane("Could not reach Cantatio server. Make sure Mobile mode is active on your PC and both devices share the same Wi-Fi.")
                    }
                }
            }

            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(
                    webView: WebView?,
                    filePathCallback: ValueCallback<Array<Uri>>?,
                    fileChooserParams: FileChooserParams?
                ): Boolean {
                    this@MainActivity.filePathCallback?.onReceiveValue(null)
                    this@MainActivity.filePathCallback = filePathCallback
                    val intent = Intent(Intent.ACTION_GET_CONTENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "*/*"
                    }
                    try {
                        fileChooserLauncher.launch(Intent.createChooser(intent, "Open score or photo"))
                    } catch (_: Exception) {
                        this@MainActivity.filePathCallback?.onReceiveValue(null)
                        this@MainActivity.filePathCallback = null
                        return false
                    }
                    return true
                }
            }

            setDownloadListener(DownloadListener { url, userAgent, contentDisposition, mimetype, _ ->
                try {
                    val filename = URLUtil.guessFileName(url, contentDisposition, mimetype)
                    val request = DownloadManager.Request(Uri.parse(url)).apply {
                        setMimeType(mimetype)
                        addRequestHeader("User-Agent", userAgent)
                        setTitle(filename)
                        setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                        setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, filename)
                    }
                    val dm = getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
                    dm.enqueue(request)
                    Toast.makeText(this@MainActivity, "Downloading $filename...", Toast.LENGTH_SHORT).show()
                } catch (e: Exception) {
                    Toast.makeText(this@MainActivity, "Download failed: ${e.message}", Toast.LENGTH_LONG).show()
                }
            })
        }

        connectPane = buildConnectPane()
        root.addView(webView, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT
        ))
        root.addView(connectPane, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT
        ))
        setContentView(root)

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (connectPane.visibility == View.VISIBLE && webView.url != null) {
                    connectPane.visibility = View.GONE
                } else if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                }
            }
        })

        val savedUrl = prefs.getString("server_url", null)
            ?.takeIf { it.isNotBlank() }
            ?: BuildConfig.DEFAULT_SERVER_URL.takeIf { it.isNotBlank() }

        if (savedUrl != null) {
            urlInput.setText(savedUrl)
            connectTo(savedUrl)
        } else {
            showConnectPane("")
        }
    }

    private fun buildConnectPane(): LinearLayout {
        val pad = (28 * resources.displayMetrics.density).toInt()
        val gap = (14 * resources.displayMetrics.density).toInt()

        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0c101d"))
            setPadding(pad, pad, pad, pad)
        }

        val logo = TextView(this).apply {
            text = "cantatio."
            textSize = 38f
            typeface = Typeface.SERIF
            setTypeface(typeface, Typeface.BOLD)
            setTextColor(Color.parseColor("#f1f4ff"))
            gravity = Gravity.CENTER
        }

        val subtitle = TextView(this).apply {
            text = "Enter your Cantatio server address\n(from the Mobile button on Cantatio Desktop)"
            textSize = 14f
            setTextColor(Color.parseColor("#8b97bc"))
            gravity = Gravity.CENTER
            setPadding(0, gap / 2, 0, gap * 2)
        }

        urlInput = EditText(this).apply {
            hint = "http://192.168.1.10:8765"
            setHintTextColor(Color.parseColor("#5c6788"))
            setTextColor(Color.parseColor("#f1f4ff"))
            setBackgroundColor(Color.parseColor("#182035"))
            setPadding(gap, gap, gap, gap)
            isSingleLine = true
        }

        errorLabel = TextView(this).apply {
            textSize = 13f
            setTextColor(Color.parseColor("#ffb8c3"))
            gravity = Gravity.CENTER
            setPadding(0, gap, 0, 0)
            visibility = View.GONE
        }

        val btnConnect = Button(this).apply {
            text = "Connect"
            isAllCaps = false
            textSize = 16f
            setTextColor(Color.parseColor("#151e47"))
            setBackgroundColor(Color.parseColor("#a6b4ff"))
            setOnClickListener {
                val raw = urlInput.text.toString().trim()
                if (raw.isEmpty()) {
                    errorLabel.text = "Please enter the server URL shown on your PC."
                    errorLabel.visibility = View.VISIBLE
                    return@setOnClickListener
                }
                val normalized = if (raw.startsWith("http://") || raw.startsWith("https://")) raw else "http://$raw"
                prefs.edit().putString("server_url", normalized).apply()
                connectTo(normalized)
            }
        }

        container.addView(logo)
        container.addView(subtitle)
        container.addView(urlInput, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ))
        container.addView(errorLabel)
        val btnParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = gap }
        container.addView(btnConnect, btnParams)
        return container
    }

    private fun connectTo(url: String) {
        errorLabel.visibility = View.GONE
        connectPane.visibility = View.GONE
        webView.loadUrl(url)
    }

    private fun showConnectPane(message: String) {
        if (message.isNotEmpty()) {
            errorLabel.text = message
            errorLabel.visibility = View.VISIBLE
        } else {
            errorLabel.visibility = View.GONE
        }
        connectPane.visibility = View.VISIBLE
    }
}
