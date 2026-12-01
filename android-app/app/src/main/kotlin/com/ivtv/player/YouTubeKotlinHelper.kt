package com.ivtv.player

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.security.MessageDigest

class YouTubeKotlinHelper(private val filesDir: File) {

    private val authFile = File(filesDir, "youtube_auth.json")
    private val webUa =
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    private val iosUa = "com.google.ios.youtube/20.03.02 (iPhone16,2; U; CPU iOS 18_2_1 like Mac OS X;)"
    val vrUa = "com.google.android.youtube/20.10.38 (Linux; U; Android 14) gzip"

    private val defaultWebClientId = ""
    private val defaultWebClientSecret = ""
    private val defaultTvClientId = ""
    private val defaultTvClientSecret = ""

    @Synchronized
    private fun loadState(): JSONObject {
        val obj = if (authFile.exists()) {
            try { JSONObject(authFile.readText(StandardCharsets.UTF_8)) } catch (_: Exception) { JSONObject() }
        } else JSONObject()
        if (obj.optString("clientId").isBlank()) obj.put("clientId", defaultWebClientId)
        if (obj.optString("clientSecret").isBlank()) obj.put("clientSecret", defaultWebClientSecret)
        if (obj.optString("tvClientId").isBlank()) obj.put("tvClientId", defaultTvClientId)
        if (obj.optString("tvClientSecret").isBlank()) obj.put("tvClientSecret", defaultTvClientSecret)
        return obj
    }

    @Synchronized
    private fun saveState(st: JSONObject) {
        try {
            authFile.writeText(st.toString(2), StandardCharsets.UTF_8)
        } catch (_: Exception) {}
    }

    fun publicAccountStatus(): JSONObject {
        val st = loadState()
        val signedIn = st.optBoolean("signedIn", false) &&
                (st.optString("accessToken").isNotBlank() || st.optString("cookieHeader").isNotBlank())
        return JSONObject().apply {
            put("signedIn", signedIn)
            put("mode", st.optString("mode", ""))
            put("displayName", st.optString("displayName", ""))
            put("handle", st.optString("handle", ""))
            put("avatar", st.optString("avatar", ""))
            put("clientId", st.optString("clientId", ""))
        }
    }

    fun signOut(): JSONObject {
        val st = loadState()
        val clean = JSONObject().apply {
            put("clientId", st.optString("clientId", ""))
            put("clientSecret", st.optString("clientSecret", ""))
        }
        saveState(clean)
        return publicAccountStatus()
    }

    private fun extractCookieMap(cookieHeader: String): Map<String, String> {
        val map = HashMap<String, String>()
        cookieHeader.split(";").forEach { part ->
            val idx = part.indexOf('=')
            if (idx > 0) {
                map[part.substring(0, idx).trim()] = part.substring(idx + 1).trim()
            }
        }
        return map
    }

    private fun sapisidHash(cookieHeader: String, origin: String): String {
        val cmap = extractCookieMap(cookieHeader)
        val sapisid = cmap["SAPISID"] ?: cmap["__Secure-3PAPISID"] ?: cmap["__Secure-1PAPISID"] ?: return ""
        val ts = System.currentTimeMillis() / 1000L
        val md = MessageDigest.getInstance("SHA-1")
        val digest = md.digest("$ts $sapisid $origin".toByteArray(StandardCharsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
        return "SAPISIDHASH ${ts}_$digest"
    }

    private fun innertubePost(endpoint: String, payload: JSONObject, cookieHeader: String, origin: String): String {
        val conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            connectTimeout = 10000
            readTimeout = 12000
            setRequestProperty("Content-Type", "application/json")
            setRequestProperty("User-Agent", webUa)
            setRequestProperty("Origin", origin)
            setRequestProperty("Referer", "$origin/")
            if (cookieHeader.isNotBlank()) {
                setRequestProperty("Cookie", cookieHeader)
                val auth = sapisidHash(cookieHeader, origin)
                if (auth.isNotBlank()) {
                    setRequestProperty("Authorization", auth)
                    setRequestProperty("X-Origin", origin)
                    setRequestProperty("X-Goog-AuthUser", "0")
                }
            } else {
                setRequestProperty("Cookie", "SOCS=CAI")
            }
        }
        conn.outputStream.use { it.write(payload.toString().toByteArray(StandardCharsets.UTF_8)) }
        val stream = if (conn.responseCode < 400) conn.inputStream else conn.errorStream
        return stream?.readBytes()?.toString(StandardCharsets.UTF_8).orEmpty()
    }

    fun saveCookieSession(rawCookie: String): JSONObject {
        val cleaned = rawCookie.trim().removePrefix("Cookie:").removePrefix("cookie:").trim()
        val cmap = extractCookieMap(cleaned)
        val hasAuth = listOf("SAPISID", "__Secure-3PAPISID", "__Secure-1PAPISID", "SID", "__Secure-3PSID")
            .any { cmap.containsKey(it) }
        if (!hasAuth) {
            throw IllegalArgumentException("Missing YouTube session cookies — please complete Google Sign-In first.")
        }

        var displayName = "YouTube Signed In"
        var handle = ""
        var avatar = ""
        try {
            val ctx = JSONObject("""{"context":{"client":{"clientName":"WEB","clientVersion":"2.20250220.01.00","hl":"en","gl":"GB"}}}""")
            val accRaw = innertubePost("https://www.youtube.com/youtubei/v1/account/account_menu?prettyPrint=false", ctx, cleaned, "https://www.youtube.com")
            Regex(""""accountName":\s*\{"simpleText":\s*"([^"]+)"""").find(accRaw)?.let { displayName = it.groupValues[1] }
            Regex(""""channelHandle":\s*\{"simpleText":\s*"([^"]+)"""").find(accRaw)?.let { handle = it.groupValues[1] }
            Regex(""""accountPhoto":\s*\{"thumbnails":\s*\[\{"url":\s*"([^"]+)"""").find(accRaw)?.let { avatar = it.groupValues[1] }
        } catch (_: Exception) {}

        val st = loadState().apply {
            put("signedIn", true)
            put("mode", "cookie")
            put("cookieHeader", cleaned)
            put("displayName", displayName)
            put("handle", handle)
            put("avatar", avatar)
        }
        saveState(st)
        return publicAccountStatus()
    }

    fun saveOAuthConfig(clientId: String, clientSecret: String): JSONObject {
        val st = loadState().apply {
            if (clientId.isNotBlank()) put("clientId", clientId.trim())
            if (clientSecret.isNotBlank()) put("clientSecret", clientSecret.trim())
        }
        saveState(st)
        return publicAccountStatus()
    }

    fun saveOAuthToken(accessToken: String, refreshToken: String, expiresIn: Long): JSONObject {
        val st = loadState().apply {
            put("signedIn", true)
            put("mode", "oauth")
            put("accessToken", accessToken)
            if (refreshToken.isNotBlank()) put("refreshToken", refreshToken)
            put("tokenExpiry", (System.currentTimeMillis() / 1000L) + expiresIn - 60)
            if (optString("displayName").isBlank()) put("displayName", "Google YouTube Account")
        }
        saveState(st)
        return publicAccountStatus()
    }

    fun startDeviceCode(clientId: String, clientSecret: String): JSONObject {
        val st = loadState()
        val cid = clientId.ifBlank { st.optString("tvClientId", defaultTvClientId) }.trim()
        val csec = clientSecret.ifBlank { st.optString("tvClientSecret", defaultTvClientSecret) }.trim()
        if (cid.isBlank()) {
            return JSONObject().put("success", false).put("error", "Enter a Google OAuth Client ID first.")
        }
        st.put("clientId", cid)
        if (csec.isNotBlank()) st.put("clientSecret", csec)

        val body = "client_id=${URLEncoder.encode(cid, "UTF-8")}&scope=${URLEncoder.encode("https://www.googleapis.com/auth/youtube.readonly", "UTF-8")}"
        val conn = (URL("https://oauth2.googleapis.com/device/code").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
        }
        conn.outputStream.use { it.write(body.toByteArray(StandardCharsets.UTF_8)) }
        if (conn.responseCode >= 400) {
            val err = conn.errorStream?.readBytes()?.toString(StandardCharsets.UTF_8).orEmpty()
            return JSONObject().put("success", false).put("error", err.ifBlank { "Google Device Code request failed" })
        }
        val data = JSONObject(conn.inputStream.readBytes().toString(StandardCharsets.UTF_8))
        val df = JSONObject().apply {
            put("device_code", data.optString("device_code"))
            put("user_code", data.optString("user_code"))
            put("verification_url", data.optString("verification_url", "https://www.google.com/device"))
            put("interval", data.optInt("interval", 5))
            put("expires_at", (System.currentTimeMillis() / 1000L) + data.optInt("expires_in", 1800))
        }
        st.put("deviceFlow", df)
        saveState(st)
        return JSONObject().apply {
            put("success", true)
            put("userCode", df.optString("user_code"))
            put("verificationUrl", df.optString("verification_url"))
            put("interval", df.optInt("interval", 5))
        }
    }

    fun pollDeviceCode(): JSONObject {
        val st = loadState()
        val df = st.optJSONObject("deviceFlow") ?: return JSONObject().put("success", false).put("status", "expired")
        val cid = st.optString("tvClientId", defaultTvClientId)
        val csec = st.optString("tvClientSecret", defaultTvClientSecret)
        val code = df.optString("device_code")
        val sb = StringBuilder("client_id=${URLEncoder.encode(cid, "UTF-8")}&code=${URLEncoder.encode(code, "UTF-8")}&grant_type=${URLEncoder.encode("urn:ietf:params:oauth:grant-type:device_code", "UTF-8")}")
        if (csec.isNotBlank()) sb.append("&client_secret=${URLEncoder.encode(csec, "UTF-8")}")

        val conn = (URL("https://oauth2.googleapis.com/token").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
        }
        conn.outputStream.use { it.write(sb.toString().toByteArray(StandardCharsets.UTF_8)) }
        if (conn.responseCode < 400) {
            val tdata = JSONObject(conn.inputStream.readBytes().toString(StandardCharsets.UTF_8))
            val tok = tdata.optString("access_token")
            if (tok.isNotBlank()) {
                st.remove("deviceFlow")
                saveState(st)
                val acc = saveOAuthToken(tok, tdata.optString("refresh_token"), tdata.optLong("expires_in", 3600))
                return JSONObject().put("success", true).put("status", "connected").put("account", acc)
            }
        } else {
            val err = conn.errorStream?.readBytes()?.toString(StandardCharsets.UTF_8).orEmpty()
            if (err.contains("authorization_pending") || err.contains("slow_down")) {
                return JSONObject().put("success", true).put("status", "pending")
            }
            return JSONObject().put("success", false).put("status", "error").put("error", err)
        }
        return JSONObject().put("success", true).put("status", "pending")
    }

    private fun parseTracksFromRawJson(raw: String, maxItems: Int = 70): JSONArray {
        val arr = JSONArray()
        val seen = HashSet<String>()
        // Match playlistVideoRenderer, videoRenderer, or musicResponsiveListItemRenderer blocks
        val vidRegex = Regex(""""videoId":\s*"([a-zA-Z0-9_-]{11})".*?"(?:title|text)":\s*\{(?:"simpleText":\s*"([^"]+)"|"runs":\s*\[\{"text":\s*"([^"]+)""")
        vidRegex.findAll(raw).forEach { m ->
            if (arr.length() >= maxItems) return@forEach
            val vid = m.groupValues[1]
            val title = m.groupValues[2].ifBlank { m.groupValues[3] }
            if (vid.isNotBlank() && title.isNotBlank() && !title.startsWith("[Deleted") && seen.add(vid)) {
                arr.put(JSONObject().apply {
                    put("videoId", vid)
                    put("title", title)
                    put("channel", "YouTube Music")
                    put("duration", "MUSIC")
                    put("isLive", false)
                    put("isYouTubeMusic", true)
                    put("thumbnail", "https://i.ytimg.com/vi/$vid/hqdefault.jpg")
                })
            }
        }
        return arr
    }

    private fun parsePlaylistsFromRawJson(raw: String, maxItems: Int = 40): JSONArray {
        val arr = JSONArray()
        val seen = HashSet<String>()
        val plRegex = Regex("""(?:"playlistId":\s*"(PL[a-zA-Z0-9_-]+|OLAK[a-zA-Z0-9_-]+)"|"browseId":\s*"VL(PL[a-zA-Z0-9_-]+|OLAK[a-zA-Z0-9_-]+)"|"contentId":\s*"(PL[a-zA-Z0-9_-]+)").*?"(?:title|content)":\s*(?:\{"simpleText":\s*"([^"]+)"|\{"runs":\s*\[\{"text":\s*"([^"]+)"|"([^"]+)")""")
        plRegex.findAll(raw).forEach { m ->
            if (arr.length() >= maxItems) return@forEach
            val pid = m.groupValues[1].ifBlank { m.groupValues[2] }.ifBlank { m.groupValues[3] }
            val title = m.groupValues[4].ifBlank { m.groupValues[5] }.ifBlank { m.groupValues[6] }
            if (pid.isNotBlank() && title.isNotBlank() && seen.add(pid)) {
                arr.put(JSONObject().apply {
                    put("playlistId", pid)
                    put("title", title)
                    put("countText", "Playlist")
                    put("thumbnail", "assets/images/hero-cinema-neon.jpg")
                })
            }
        }
        return arr
    }

    fun getPersonalLibrary(): JSONObject {
        val st = loadState()
        val acc = publicAccountStatus()
        if (!acc.optBoolean("signedIn")) {
            return JSONObject().put("success", true).put("signedIn", false)
                .put("account", acc).put("likedMusic", JSONArray()).put("playlists", JSONArray())
        }

        var liked = JSONArray()
        var playlists = JSONArray()

        if (st.optString("mode") == "cookie") {
            val cookie = st.optString("cookieHeader")
            try {
                val ytmPayload = JSONObject("""{"browseId":"VLLM","context":{"client":{"clientName":"WEB_REMIX","clientVersion":"1.20250219.01.00","hl":"en","gl":"GB"}}}""")
                liked = parseTracksFromRawJson(innertubePost("https://music.youtube.com/youtubei/v1/browse?prettyPrint=false", ytmPayload, cookie, "https://music.youtube.com"))
            } catch (_: Exception) {}
            try {
                val plPayload = JSONObject("""{"browseId":"FEplaylist_aggregation","context":{"client":{"clientName":"WEB","clientVersion":"2.20250220.01.00","hl":"en","gl":"GB"}}}""")
                playlists = parsePlaylistsFromRawJson(innertubePost("https://www.youtube.com/youtubei/v1/browse?prettyPrint=false", plPayload, cookie, "https://www.youtube.com"))
            } catch (_: Exception) {}
        }

        return JSONObject().apply {
            put("success", true)
            put("signedIn", true)
            put("account", acc)
            put("likedMusic", liked)
            put("playlists", playlists)
        }
    }

    fun getPlaylistTracks(playlistId: String): JSONObject {
        val pid = playlistId.removePrefix("VL").trim()
        if (pid == "LM" || pid == "LL") {
            val lib = getPersonalLibrary()
            return JSONObject().put("success", true).put("playlistId", pid)
                .put("title", "Liked Music").put("items", lib.optJSONArray("likedMusic") ?: JSONArray())
        }
        val st = loadState()
        val cookie = if (st.optBoolean("signedIn") && st.optString("mode") == "cookie") st.optString("cookieHeader") else ""
        val payload = JSONObject("""{"browseId":"VL$pid","context":{"client":{"clientName":"WEB","clientVersion":"2.20250220.01.00","hl":"en","gl":"GB"}}}""")
        val raw = try {
            innertubePost("https://www.youtube.com/youtubei/v1/browse?prettyPrint=false", payload, cookie, "https://www.youtube.com")
        } catch (_: Exception) { "" }
        return JSONObject().put("success", true).put("playlistId", pid)
            .put("title", "Playlist").put("items", parseTracksFromRawJson(raw, 80))
    }

    fun searchYouTube(query: String): JSONObject {
        if (query.isBlank()) return JSONObject().put("success", true).put("items", JSONArray())
        val payload = JSONObject().apply {
            put("query", query)
            put("context", JSONObject("""{"client":{"clientName":"WEB","clientVersion":"2.20250220.01.00","hl":"en","gl":"GB"}}"""))
        }
        val raw = try {
            innertubePost("https://www.youtube.com/youtubei/v1/search?prettyPrint=false", payload, "", "https://www.youtube.com")
        } catch (_: Exception) { "" }
        return JSONObject().put("success", true).put("items", parseTracksFromRawJson(raw, 20))
    }

    fun resolveDirectStream(videoId: String): JSONObject {
        var hlsUrl = ""
        var directUrl = ""
        var title = ""
        var author = ""

        try {
            val iosPayload = JSONObject().apply {
                put("videoId", videoId)
                put("context", JSONObject("""{"client":{"clientName":"IOS","clientVersion":"20.03.02","deviceMake":"Apple","deviceModel":"iPhone16,2","osName":"iPhone","osVersion":"18.2.1.22C161","hl":"en","gl":"GB"}}"""))
            }
            val conn = (URL("https://www.youtube.com/youtubei/v1/player?prettyPrint=false").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                setRequestProperty("User-Agent", iosUa)
            }
            conn.outputStream.use { it.write(iosPayload.toString().toByteArray(StandardCharsets.UTF_8)) }
            val iosJson = JSONObject(conn.inputStream.readBytes().toString(StandardCharsets.UTF_8))
            iosJson.optJSONObject("videoDetails")?.let {
                title = it.optString("title")
                author = it.optString("author")
            }
            iosJson.optJSONObject("streamingData")?.optString("hlsManifestUrl")?.takeIf { it.isNotBlank() }?.let {
                hlsUrl = "/api/proxy/hls?url=${URLEncoder.encode(it, "UTF-8")}"
            }
        } catch (_: Exception) {}

        try {
            val vrPayload = JSONObject().apply {
                put("videoId", videoId)
                put("context", JSONObject("""{"client":{"clientName":"ANDROID","clientVersion":"20.10.38","androidSdkVersion":34,"osName":"Android","osVersion":"14","hl":"en","gl":"GB"}}"""))
            }
            val conn = (URL("https://www.youtube.com/youtubei/v1/player?prettyPrint=false").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                setRequestProperty("User-Agent", vrUa)
            }
            conn.outputStream.use { it.write(vrPayload.toString().toByteArray(StandardCharsets.UTF_8)) }
            val vrJson = JSONObject(conn.inputStream.readBytes().toString(StandardCharsets.UTF_8))
            vrJson.optJSONObject("videoDetails")?.let {
                if (title.isBlank()) title = it.optString("title")
                if (author.isBlank()) author = it.optString("author")
            }
            val sd = vrJson.optJSONObject("streamingData")
            if (hlsUrl.isBlank()) {
                sd?.optString("hlsManifestUrl")?.takeIf { it.isNotBlank() }?.let {
                    hlsUrl = "/api/proxy/hls?url=${URLEncoder.encode(it, "UTF-8")}"
                }
            }
            val fmts = sd?.optJSONArray("formats")
            if (fmts != null && fmts.length() > 0) {
                val u = fmts.getJSONObject(0).optString("url")
                if (u.isNotBlank()) directUrl = "/api/youtube/media?url=${URLEncoder.encode(u, "UTF-8")}"
            }
        } catch (_: Exception) {}

        if (hlsUrl.isBlank() && directUrl.isBlank()) {
            return JSONObject().put("success", false).put("error", "Stream unavailable")
        }
        return JSONObject().apply {
            put("success", true)
            put("videoId", videoId)
            put("title", title)
            put("author", author)
            put("hlsUrl", hlsUrl)
            put("directUrl", directUrl)
        }
    }

    fun proxyMedia(output: OutputStream, targetUrl: String, clientHeaders: Map<String, String>) {
        val conn = (URL(targetUrl).openConnection() as HttpURLConnection).apply {
            connectTimeout = 10000
            readTimeout = 15000
            setRequestProperty("User-Agent", vrUa)
            clientHeaders["range"]?.let { setRequestProperty("Range", it) }
        }
        val code = conn.responseCode
        val ctype = conn.contentType ?: "video/mp4"
        val clen = conn.getHeaderField("Content-Length")
        val crange = conn.getHeaderField("Content-Range")
        val hdr = StringBuilder("HTTP/1.1 $code OK\r\nContent-Type: $ctype\r\nAccess-Control-Allow-Origin: *\r\nAccept-Ranges: bytes\r\n")
        if (!clen.isNullOrBlank()) hdr.append("Content-Length: $clen\r\n")
        if (!crange.isNullOrBlank()) hdr.append("Content-Range: $crange\r\n")
        hdr.append("Connection: close\r\n\r\n")
        output.write(hdr.toString().toByteArray(StandardCharsets.US_ASCII))
        conn.inputStream.use { inp ->
            val buf = ByteArray(65536)
            while (true) {
                val n = inp.read(buf)
                if (n <= 0) break
                output.write(buf, 0, n)
            }
        }
        output.flush()
    }
}
