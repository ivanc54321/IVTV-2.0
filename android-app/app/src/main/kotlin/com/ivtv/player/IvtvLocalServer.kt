package com.ivtv.player

import android.content.res.AssetManager
import android.util.Base64
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.BufferedReader
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.io.InputStreamReader
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URI
import java.net.URL
import java.net.URLDecoder
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.regex.Pattern

class IvtvLocalServer(private val assets: AssetManager, filesDir: File? = null) {

    private val ytHelper = filesDir?.let { YouTubeKotlinHelper(it) }

    @Volatile
    private var running = false
    private var serverSocket: ServerSocket? = null
    private val pool = Executors.newCachedThreadPool()

    var port: Int = 5199
        private set

    private data class TokenEntry(val token: String, val expiresAtMs: Long)
    private val activeTokens = ConcurrentHashMap<String, TokenEntry>()

    private val userAgent =
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

    private val channelSlugs = mapOf(
        "sky-sports-f1-uk" to "SkySportsF1",
        "sky-sports-premier-league-uk" to "skysportspremierleague",
        "sky-sports-tennis-uk" to "skysportstennisuk",
        "sky-sports-action-uk" to "skysportsaction",
        "sky-sports-main-event-live-uk" to "skysportsmainevent",
        "sky-sports-cricket-uk" to "skysportscricketuk",
        "sky-sports-golf-uk" to "skysportsgolfuk",
        "sky-sports-racing-uk" to "SkySportsRacing",
        "sky-sports-news-uk" to "skysportsnews",
        "sky-sports-mix-uk" to "skysportsmixuk",
        "sky-sports-football-uk" to "SkySportsFootballUK",
        "sky-sports-plus-uk" to "skysportsplus",
        "sky-sports-laliga-uk" to "ViaplayLaLigaUK",
        "trace-sports" to "TraceSports",
        "rally-tv" to "WRC",
        "sky-atlantic-uk" to "SkyAtlantic",
        "sky-showcase" to "SkyAtlantic",
        "sky-comedy-uk" to "SkyComedyUK",
        "sky-crime-uk" to "SkyCrimeUK",
        "sky-history-uk" to "SkyHistoryUK",
        "sky-arts-uk" to "SkyArtsUK",
        "gold-uk" to "GoldUK",
        "s4c-uk" to "S4CUK",
        "itv1-uk" to "ITV1",
        "itv2-uk" to "ITV2",
        "itv3-uk" to "ITV3",
        "itv4-uk" to "ITV4",
        "itv1" to "ITV1",
        "itv2" to "ITV2",
        "itv3" to "ITV3",
        "itv4" to "ITV4",
        "bbc-one-uk" to "BBConeUK",
        "bbc-two-uk" to "BBCTwoUK",
        "bbc-three-uk" to "BBCThreeUK",
        "bbc-one" to "BBConeUK",
        "bbc-two" to "BBCTwoUK",
        "bbc-three" to "BBCThreeUK",
        "sky-cinema-action-uk" to "SkyCinemaActionUK",
        "sky-cinema-hits-uk" to "SkyCinemaHitsUK",
        "sky-cinema-thriller-uk" to "SkyCinemaThrillerUK",
        "sky-cinema-select-uk" to "SkyCinemaSelectUK",
        "sky-cinema-drama-uk" to "SkyCinemaDramaUK",
        "sky-cinema-greats-uk" to "SkyCinemaGreatsUK",
        "sky-cinema-sci-fi-horror-uk" to "SkyCinemaSciFiHorrorUK",
        "sky-cinema-family-uk" to "SkyCinemaFamilyUK",
        "sky-cinema-premiere-uk" to "SkyCinemaPremiereUK",
        "sky-cinema-comedy-uk" to "SkyCinemaComedyUK",
        "film4-uk" to "Film4",
        "film4" to "Film4",
        "sky-news" to "SkyNews",
        "bbc-news-uk" to "BBCNewsUK",
        "gb-news" to "GBNEWS",
        "reuters" to "Reuters"
    )

    fun start(): Int {
        if (running) return port
        val loopback = InetAddress.getByName("127.0.0.1")
        serverSocket = try {
            ServerSocket(5199, 64, loopback)
        } catch (_: Exception) {
            ServerSocket(0, 64, loopback)
        }
        port = serverSocket!!.localPort
        running = true

        pool.execute {
            while (running) {
                try {
                    val client = serverSocket?.accept() ?: break
                    pool.execute { handleClient(client) }
                } catch (_: Exception) {
                    if (!running) break
                }
            }
        }
        return port
    }

    fun stop() {
        running = false
        try {
            serverSocket?.close()
        } catch (_: Exception) {
        }
    }

    private fun handleClient(socket: Socket) {
        socket.use { client ->
            try {
                client.soTimeout = 15000
                val input = BufferedInputStream(client.getInputStream())
                val output = client.getOutputStream()

                val requestLine = readLine(input) ?: return
                val parts = requestLine.split(" ")
                if (parts.size < 2) return
                val method = parts[0].uppercase()
                val rawTarget = parts[1]

                val headers = HashMap<String, String>()
                while (true) {
                    val line = readLine(input) ?: break
                    if (line.isEmpty()) break
                    val idx = line.indexOf(':')
                    if (idx > 0) {
                        headers[line.substring(0, idx).trim().lowercase()] =
                            line.substring(idx + 1).trim()
                    }
                }

                val contentLength = headers["content-length"]?.toIntOrNull() ?: 0
                val requestBody = if (contentLength > 0 && contentLength < 2_000_000) {
                    val buf = ByteArray(contentLength)
                    var readTotal = 0
                    while (readTotal < contentLength) {
                        val n = input.read(buf, readTotal, contentLength - readTotal)
                        if (n <= 0) break
                        readTotal += n
                    }
                    String(buf, 0, readTotal, StandardCharsets.UTF_8)
                } else ""

                if (method == "OPTIONS") {
                    sendResponse(output, 204, "No Content", "text/plain", ByteArray(0))
                    return
                }

                val qIdx = rawTarget.indexOf('?')
                val path = if (qIdx >= 0) rawTarget.substring(0, qIdx) else rawTarget
                val query = if (qIdx >= 0) rawTarget.substring(qIdx + 1) else ""
                val params = parseQuery(query)

                when {
                    path == "/api/proxy/hls" -> {
                        val targetUrl = params["url"].orEmpty()
                        val ref = params["ref"]
                        handleProxyHls(output, targetUrl, ref, headers)
                    }
                    path == "/api/stream" -> {
                        val channelId = params["channel"].orEmpty()
                        val force = params["refresh"] in listOf("1", "true", "yes") ||
                                params["force"] in listOf("1", "true", "yes")
                        handleApiStream(output, channelId, force)
                    }
                    path == "/api/refresh_token" && method == "POST" -> {
                        handleRefreshToken(output, requestBody)
                    }
                    path == "/api/epg" || path == "/api/epg/refresh" -> {
                        handleApiEpg(output, params["channel"])
                    }
                    path == "/api/youtube/account" && ytHelper != null -> {
                        sendJson(output, 200, JSONObject().put("success", true).put("account", ytHelper.publicAccountStatus()).toString())
                    }
                    path == "/api/youtube/library" && ytHelper != null -> {
                        sendJson(output, 200, ytHelper.getPersonalLibrary().toString())
                    }
                    path == "/api/youtube/playlist" && ytHelper != null -> {
                        sendJson(output, 200, ytHelper.getPlaylistTracks(params["list"].orEmpty()).toString())
                    }
                    path == "/api/youtube/search" && ytHelper != null -> {
                        sendJson(output, 200, ytHelper.searchYouTube(params["q"].orEmpty()).toString())
                    }
                    path == "/api/youtube/stream" && ytHelper != null -> {
                        sendJson(output, 200, ytHelper.resolveDirectStream(params["v"].orEmpty()).toString())
                    }
                    path == "/api/youtube/media" && ytHelper != null -> {
                        ytHelper.proxyMedia(output, params["url"].orEmpty(), headers)
                    }
                    path == "/api/youtube/cookies" && method == "POST" && ytHelper != null -> {
                        try {
                            val body = JSONObject(requestBody.ifBlank { "{}" })
                            val acc = ytHelper.saveCookieSession(body.optString("cookie"))
                            val lib = ytHelper.getPersonalLibrary()
                            sendJson(output, 200, JSONObject().put("success", true).put("account", acc).put("library", lib).toString())
                        } catch (e: Exception) {
                            sendJson(output, 400, JSONObject().put("success", false).put("error", e.message ?: "Cookie error").toString())
                        }
                    }
                    path == "/api/youtube/oauth-config" && method == "POST" && ytHelper != null -> {
                        val body = JSONObject(requestBody.ifBlank { "{}" })
                        val acc = ytHelper.saveOAuthConfig(body.optString("clientId"), body.optString("clientSecret"))
                        sendJson(output, 200, JSONObject().put("success", true).put("account", acc).toString())
                    }
                    path == "/api/youtube/device/code" && method == "POST" && ytHelper != null -> {
                        val body = JSONObject(requestBody.ifBlank { "{}" })
                        sendJson(output, 200, ytHelper.startDeviceCode(body.optString("clientId"), body.optString("clientSecret")).toString())
                    }
                    path == "/api/youtube/device/poll" && method == "POST" && ytHelper != null -> {
                        sendJson(output, 200, ytHelper.pollDeviceCode().toString())
                    }
                    path == "/api/youtube/signout" && method == "POST" && ytHelper != null -> {
                        sendJson(output, 200, JSONObject().put("success", true).put("account", ytHelper.signOut()).toString())
                    }
                    path.startsWith("/api/user/") || path.startsWith("/api/auth/") -> {
                        sendJson(output, 401, """{"success":false,"error":"Local device mode"}""")
                    }
                    else -> {
                        serveStaticAsset(output, path, headers)
                    }
                }
            } catch (_: Exception) {
            }
        }
    }

    private fun handleProxyHls(
        output: OutputStream,
        initialUrl: String,
        refererOverrideParam: String?,
        clientHeaders: Map<String, String>
    ) {
        if (initialUrl.isBlank()) {
            sendResponse(output, 400, "Bad Request", "text/plain", "Missing target url".toByteArray())
            return
        }

        var targetUrl = if (initialUrl.startsWith("/")) "http://127.0.0.1:$port$initialUrl" else initialUrl
        var refererOverride = refererOverrideParam
        if (refererOverride.isNullOrBlank()) {
            refererOverride = when {
                targetUrl.contains("bluetier.top") || targetUrl.contains("wideiptv.top") -> "https://wideiptv.top/"
                targetUrl.contains("bbc") -> "https://www.bbc.co.uk/"
                else -> null
            }
        }

        val slug = extractSlugFromUrl(targetUrl)
        if (slug != null && targetUrl.contains("token=")) {
            val fresh = getValidTokenForSlug(slug, forceNew = false)
            if (!fresh.isNullOrBlank()) {
                targetUrl = targetUrl.replace(Regex("token=[^&]+"), "token=$fresh")
            }
        }

        var conn: HttpURLConnection? = null
        var statusCode = 502

        for (attempt in 0..1) {
            try {
                val c = (URL(targetUrl).openConnection() as HttpURLConnection).apply {
                    instanceFollowRedirects = true
                    connectTimeout = 10000
                    readTimeout = 12000
                    setRequestProperty("User-Agent", userAgent)
                    setRequestProperty("Accept", "*/*")
                    if (!refererOverride.isNullOrBlank()) {
                        setRequestProperty("Referer", refererOverride)
                        if (refererOverride.contains("wideiptv.top")) {
                            setRequestProperty("Origin", "https://wideiptv.top")
                        }
                    }
                    clientHeaders["range"]?.let { setRequestProperty("Range", it) }
                    clientHeaders["if-range"]?.let { setRequestProperty("If-Range", it) }
                }
                statusCode = c.responseCode
                if (statusCode in listOf(401, 403, 404) && slug != null && attempt == 0) {
                    c.disconnect()
                    val recovered = getValidTokenForSlug(slug, forceNew = true)
                    if (!recovered.isNullOrBlank()) {
                        targetUrl = if (targetUrl.contains("token=")) {
                            targetUrl.replace(Regex("token=[^&]+"), "token=$recovered")
                        } else {
                            val sep = if (targetUrl.contains("?")) "&" else "?"
                            "$targetUrl${sep}token=$recovered"
                        }
                        continue
                    }
                }
                conn = c
                break
            } catch (e: Exception) {
                if (attempt == 1) {
                    sendJson(output, 502, """{"error":"Upstream proxy error"}""")
                    return
                }
            }
        }

        val upstream = conn ?: run {
            sendJson(output, 502, """{"error":"Upstream connection failed"}""")
            return
        }

        try {
            if (statusCode >= 400) {
                val errBytes = upstream.errorStream?.readBytes() ?: "Upstream error $statusCode".toByteArray()
                sendResponse(output, statusCode, "Error", "text/plain", errBytes)
                return
            }

            val contentType = upstream.contentType ?: "application/octet-stream"
            val lowerUrl = targetUrl.substringBefore('?').lowercase()
            val playlistHint = lowerUrl.endsWith(".m3u8") || contentType.lowercase().contains("mpegurl")

            val stream = BufferedInputStream(upstream.inputStream)
            stream.mark(16)
            val probe = ByteArray(10)
            val probeRead = if (playlistHint) 0 else stream.read(probe).coerceAtLeast(0)
            if (!playlistHint) stream.reset()

            val probeText = String(probe, 0, probeRead, StandardCharsets.UTF_8).trimStart('\uFEFF', ' ', '\t', '\r', '\n')
            val isM3u8 = playlistHint || probeText.startsWith("#EXTM3U")

            if (isM3u8) {
                val text = stream.readBytes().toString(StandardCharsets.UTF_8)
                val activeToken = if (slug != null) getValidTokenForSlug(slug, forceNew = false) else null
                val uriRegex = Regex("""URI="([^"]+)"""")
                val rewritten = text.lines().joinToString("\n") { line ->
                    val stripped = line.trim()
                    when {
                        stripped.isEmpty() -> line
                        stripped.startsWith("#") -> {
                            if (line.contains("URI=\"")) {
                                uriRegex.replace(line) { m ->
                                    val resolved = resolveUrl(targetUrl, m.groupValues[1])
                                    val tokenized = injectToken(resolved, activeToken)
                                    """URI="${makeProxyLink(tokenized, refererOverride)}""""
                                }
                            } else line
                        }
                        else -> {
                            val resolved = resolveUrl(targetUrl, stripped)
                            val tokenized = injectToken(resolved, activeToken)
                            makeProxyLink(tokenized, refererOverride)
                        }
                    }
                }
                sendResponse(
                    output,
                    200,
                    "OK",
                    "application/vnd.apple.mpegurl",
                    rewritten.toByteArray(StandardCharsets.UTF_8),
                    extraHeaders = mapOf("Cache-Control" to "no-cache")
                )
            } else {
                val contentLength = upstream.contentLengthLong
                val extra = LinkedHashMap<String, String>()
                upstream.getHeaderField("Content-Range")?.let { extra["Content-Range"] = it }
                upstream.getHeaderField("Accept-Ranges")?.let { extra["Accept-Ranges"] = it }
                extra["Cache-Control"] = "no-cache"

                val headerBuilder = StringBuilder()
                headerBuilder.append("HTTP/1.1 $statusCode OK\r\n")
                headerBuilder.append("Content-Type: $contentType\r\n")
                headerBuilder.append("Access-Control-Allow-Origin: *\r\n")
                headerBuilder.append("Connection: close\r\n")
                if (contentLength >= 0) {
                    headerBuilder.append("Content-Length: $contentLength\r\n")
                }
                extra.forEach { (k, v) -> headerBuilder.append("$k: $v\r\n") }
                headerBuilder.append("\r\n")
                output.write(headerBuilder.toString().toByteArray(StandardCharsets.US_ASCII))

                val buf = ByteArray(16384)
                while (true) {
                    val n = stream.read(buf)
                    if (n <= 0) break
                    output.write(buf, 0, n)
                }
                output.flush()
            }
        } finally {
            upstream.disconnect()
        }
    }

    private fun handleApiStream(output: OutputStream, channelId: String, forceRefresh: Boolean) {
        val slug = channelSlugs[channelId]
        if (slug == null) {
            sendJson(output, 200, JSONObject().apply {
                put("success", false)
                put("channel", channelId)
                put("error", "Direct stream fallback")
            }.toString())
            return
        }

        val token = getValidTokenForSlug(slug, forceNew = forceRefresh)
        if (token.isNullOrBlank()) {
            sendJson(output, 200, JSONObject().apply {
                put("success", false)
                put("channel", channelId)
                put("error", "Could not acquire live stream token")
            }.toString())
            return
        }

        val directUrl = "https://bluetier.top/$slug/tracks-v1a1/mono.m3u8?token=$token"
        val proxiedUrl = makeProxyLink(directUrl, "https://wideiptv.top/")
        val json = JSONObject().apply {
            put("success", true)
            put("channel", channelId)
            put("slug", slug)
            put("streamUrl", proxiedUrl)
            put("directStreamUrl", directUrl)
            put("currentToken", token)
            put("type", "hls")
        }
        sendJson(output, 200, json.toString())
    }

    private fun handleRefreshToken(output: OutputStream, body: String) {
        try {
            val req = JSONObject(body)
            val slug = req.optString("channel", "")
            val currentToken = req.optString("current_token", "").ifBlank { null }
            val fresh = getValidTokenForSlug(slug, currentToken = currentToken, forceNew = true)
            if (!fresh.isNullOrBlank()) {
                sendJson(output, 200, JSONObject().apply {
                    put("success", true)
                    put("token", fresh)
                    put("expires_in", 300)
                }.toString())
            } else {
                sendJson(output, 502, """{"success":false,"error":"Token refresh failed"}""")
            }
        } catch (_: Exception) {
            sendJson(output, 400, """{"success":false,"error":"Invalid JSON"}""")
        }
    }

    private fun handleApiEpg(output: OutputStream, channelId: String?) {
        try {
            val raw = assets.open("www/live_epg_cache.json").use { it.readBytes() }
            if (channelId.isNullOrBlank()) {
                sendResponse(output, 200, "OK", "application/json; charset=utf-8", raw)
            } else {
                val root = JSONObject(String(raw, StandardCharsets.UTF_8))
                val channels = root.optJSONObject("channels")
                val entry = channels?.opt(channelId)
                val out = JSONObject().apply {
                    put("channel", channelId)
                    put("programs", entry ?: JSONObject.NULL)
                }.toString()
                sendJson(output, 200, out)
            }
        } catch (_: Exception) {
            sendJson(output, 200, """{"channels":{}}""")
        }
    }

    private fun serveStaticAsset(output: OutputStream, rawPath: String, clientHeaders: Map<String, String>) {
        val cleanPath = URLDecoder.decode(rawPath, "UTF-8")
            .removePrefix("/")
            .ifBlank { "index.html" }
            .replace("..", "")

        val assetPath = "www/$cleanPath"
        try {
            val bytes = assets.open(assetPath).use { it.readBytes() }
            val mime = guessMimeType(cleanPath)

            // Support HTTP Range requests for local video assets (e.g. hero intro MP4)
            val rangeHeader = clientHeaders["range"]
            if (rangeHeader != null && rangeHeader.startsWith("bytes=")) {
                val spec = rangeHeader.removePrefix("bytes=").split("-")
                val start = spec[0].toIntOrNull() ?: 0
                val end = (if (spec.size > 1 && spec[1].isNotBlank()) spec[1].toIntOrNull() else null)
                    ?.coerceAtMost(bytes.size - 1) ?: (bytes.size - 1)
                if (start in 0..end && end < bytes.size) {
                    val slice = bytes.copyOfRange(start, end + 1)
                    sendResponse(
                        output,
                        206,
                        "Partial Content",
                        mime,
                        slice,
                        mapOf(
                            "Accept-Ranges" to "bytes",
                            "Content-Range" to "bytes $start-$end/${bytes.size}"
                        )
                    )
                    return
                }
            }

            val cacheControl = if (cleanPath.endsWith(".html") || cleanPath.endsWith(".js") || cleanPath.endsWith(".css")) {
                "no-cache, no-store, must-revalidate"
            } else {
                "public, max-age=86400"
            }
            sendResponse(
                output,
                200,
                "OK",
                mime,
                bytes,
                mapOf("Cache-Control" to cacheControl, "Accept-Ranges" to "bytes")
            )
        } catch (_: Exception) {
            sendResponse(output, 404, "Not Found", "text/plain", "Not Found".toByteArray())
        }
    }

    private fun extractSlugFromUrl(url: String): String? {
        val unquoted = try {
            URLDecoder.decode(url, "UTF-8")
        } catch (_: Exception) {
            url
        }
        Regex("""bluetier\.top/([a-zA-Z0-9_-]+)/""").find(unquoted)?.let { return it.groupValues[1] }
        Regex("""wideiptv\.top/player/([a-zA-Z0-9_-]+)""").find(unquoted)?.let { return it.groupValues[1] }
        Regex("""token=([a-zA-Z0-9._-]+)""").find(unquoted)?.let { match ->
            try {
                val rawB64 = match.groupValues[1].substringBefore('.')
                val decoded = String(Base64.decode(rawB64, Base64.URL_SAFE or Base64.NO_PADDING), StandardCharsets.UTF_8)
                val first = decoded.substringBefore('|')
                if (first.isNotBlank()) return first
            } catch (_: Exception) {
            }
        }
        return null
    }

    private fun getValidTokenForSlug(slug: String, currentToken: String? = null, forceNew: Boolean = false): String? {
        if (slug.isBlank()) return currentToken
        val now = System.currentTimeMillis()
        if (!forceNew) {
            activeTokens[slug]?.let { entry ->
                if (entry.expiresAtMs - now > 75_000L) return entry.token
            }
        }

        var newToken: String? = null
        var expiresInSec = 300L

        val tokToTry = currentToken ?: activeTokens[slug]?.token
        if (!tokToTry.isNullOrBlank()) {
            try {
                val c = (URL("https://wideiptv.top/api/refresh_token.php").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    doOutput = true
                    connectTimeout = 5000
                    readTimeout = 5000
                    setRequestProperty("Content-Type", "application/json")
                    setRequestProperty("User-Agent", userAgent)
                    setRequestProperty("Referer", "https://wideiptv.top/")
                }
                val payload = JSONObject().apply {
                    put("channel", slug)
                    put("current_token", tokToTry)
                }.toString().toByteArray(StandardCharsets.UTF_8)
                c.outputStream.use { it.write(payload) }
                if (c.responseCode == 200) {
                    val resp = JSONObject(c.inputStream.readBytes().toString(StandardCharsets.UTF_8))
                    if (resp.optBoolean("success") && resp.optString("token").isNotBlank()) {
                        newToken = resp.getString("token")
                        expiresInSec = resp.optLong("expires_in", 300L)
                    }
                }
                c.disconnect()
            } catch (_: Exception) {
            }
        }

        if (newToken.isNullOrBlank()) {
            try {
                val c = (URL("https://wideiptv.top/player/$slug").openConnection() as HttpURLConnection).apply {
                    connectTimeout = 6000
                    readTimeout = 6000
                    setRequestProperty("User-Agent", userAgent)
                    setRequestProperty("Referer", "https://freeshot.live/")
                }
                if (c.responseCode == 200) {
                    val html = c.inputStream.readBytes().toString(StandardCharsets.UTF_8)
                    val m = Pattern.compile("""currentToken:\s*"([^"]+)"""").matcher(html)
                    if (m.find()) {
                        newToken = m.group(1)
                    }
                }
                c.disconnect()
            } catch (_: Exception) {
            }
        }

        if (!newToken.isNullOrBlank()) {
            activeTokens[slug] = TokenEntry(newToken, now + expiresInSec * 1000L)
            return newToken
        }
        return currentToken ?: activeTokens[slug]?.token
    }

    private fun injectToken(url: String, token: String?): String {
        if (token.isNullOrBlank() || !url.contains("bluetier.top")) return url
        return if (url.contains("token=")) {
            url.replace(Regex("token=[^&]+"), "token=$token")
        } else {
            val sep = if (url.contains("?")) "&" else "?"
            "$url${sep}token=$token"
        }
    }

    private fun resolveUrl(base: String, relative: String): String {
        return try {
            URI(base).resolve(relative).toString()
        } catch (_: Exception) {
            relative
        }
    }

    private fun makeProxyLink(url: String, ref: String?): String {
        val encUrl = URLEncoder.encode(url, "UTF-8")
        return if (!ref.isNullOrBlank()) {
            "/api/proxy/hls?url=$encUrl&ref=${URLEncoder.encode(ref, "UTF-8")}"
        } else {
            "/api/proxy/hls?url=$encUrl"
        }
    }

    private fun parseQuery(query: String): Map<String, String> {
        if (query.isBlank()) return emptyMap()
        val map = LinkedHashMap<String, String>()
        query.split("&").forEach { pair ->
            if (pair.isBlank()) return@forEach
            val idx = pair.indexOf('=')
            val key = if (idx >= 0) pair.substring(0, idx) else pair
            val value = if (idx >= 0) pair.substring(idx + 1) else ""
            try {
                map[URLDecoder.decode(key, "UTF-8")] = URLDecoder.decode(value, "UTF-8")
            } catch (_: Exception) {
                map[key] = value
            }
        }
        return map
    }

    private fun readLine(input: InputStream): String? {
        val baos = ByteArrayOutputStream()
        var prev = -1
        while (true) {
            val b = input.read()
            if (b == -1) {
                return if (baos.size() == 0) null else baos.toString("ISO-8859-1")
            }
            if (b == '\n'.code) {
                val arr = baos.toByteArray()
                val len = if (prev == '\r'.code && arr.isNotEmpty()) arr.size - 1 else arr.size
                return String(arr, 0, len, StandardCharsets.ISO_8859_1)
            }
            baos.write(b)
            prev = b
        }
    }

    private fun sendJson(output: OutputStream, status: Int, json: String) {
        sendResponse(output, status, if (status < 400) "OK" else "Error", "application/json; charset=utf-8", json.toByteArray(StandardCharsets.UTF_8))
    }

    private fun sendResponse(
        output: OutputStream,
        status: Int,
        reason: String,
        contentType: String,
        body: ByteArray,
        extraHeaders: Map<String, String> = emptyMap()
    ) {
        val sb = StringBuilder()
        sb.append("HTTP/1.1 $status $reason\r\n")
        sb.append("Content-Type: $contentType\r\n")
        sb.append("Content-Length: ${body.size}\r\n")
        sb.append("Access-Control-Allow-Origin: *\r\n")
        sb.append("Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n")
        sb.append("Access-Control-Allow-Headers: Content-Type, Authorization\r\n")
        sb.append("Connection: close\r\n")
        extraHeaders.forEach { (k, v) -> sb.append("$k: $v\r\n") }
        sb.append("\r\n")
        output.write(sb.toString().toByteArray(StandardCharsets.US_ASCII))
        if (body.isNotEmpty()) output.write(body)
        output.flush()
    }

    private fun guessMimeType(path: String): String {
        return when (path.substringAfterLast('.', "").lowercase()) {
            "html", "htm" -> "text/html; charset=utf-8"
            "css" -> "text/css; charset=utf-8"
            "js", "mjs" -> "application/javascript; charset=utf-8"
            "json", "webmanifest" -> "application/json; charset=utf-8"
            "svg" -> "image/svg+xml"
            "png" -> "image/png"
            "jpg", "jpeg" -> "image/jpeg"
            "webp" -> "image/webp"
            "ico" -> "image/x-icon"
            "woff2" -> "font/woff2"
            "woff" -> "font/woff"
            "mp4" -> "video/mp4"
            "m3u8" -> "application/vnd.apple.mpegurl"
            else -> "application/octet-stream"
        }
    }
}
