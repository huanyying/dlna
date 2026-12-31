package com.minidlna.controller

import android.os.Bundle
import android.content.Context
import android.net.wifi.WifiManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.HttpURLConnection
import java.net.URL

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { ControllerScreen() }
    }
}

private data class Track(val id: String, val title: String, val artist: String, val url: String)
private data class Snapshot(val title: String, val state: String, val position: Double, val duration: Double, val volume: Int)

@Composable
private fun ControllerScreen() {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var host by remember { mutableStateOf("http://192.168.1.10:8099") }
    var code by remember { mutableStateOf("") }
    var token by remember { mutableStateOf("") }
    var url by remember { mutableStateOf("") }
    var title by remember { mutableStateOf("") }
    var message by remember { mutableStateOf("发现桌面接收端或输入其 IP 地址") }
    var queue by remember { mutableStateOf(emptyList<Track>()) }
    var snapshot by remember { mutableStateOf(Snapshot("", "未配对", 0.0, 0.0, 50)) }
    var busy by remember { mutableStateOf(false) }

    suspend fun request(method: String, path: String, body: JSONObject? = null, authorized: Boolean = true): JSONObject = withContext(Dispatchers.IO) {
        val connection = (URL(host.trimEnd('/') + path).openConnection() as HttpURLConnection)
        connection.requestMethod = method
        connection.connectTimeout = 5000
        connection.readTimeout = 5000
        connection.setRequestProperty("Accept", "application/json")
        if (authorized && token.isNotBlank()) connection.setRequestProperty("Authorization", "Bearer $token")
        if (body != null) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.outputStream.use { it.write(body.toString().toByteArray()) }
        }
        val stream = if (connection.responseCode in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        if (connection.responseCode !in 200..299) throw IllegalStateException("HTTP ${connection.responseCode}: $text")
        JSONObject(text)
    }

    suspend fun refresh() {
        if (token.isBlank()) return
        val data = request("GET", "/api/playlist")
        val rows = data.getJSONArray("items")
        queue = (0 until rows.length()).map { i -> rows.getJSONObject(i).let { Track(it.getString("id"), it.getString("title"), it.optString("artist"), it.getString("url")) } }
        val status = request("GET", "/api/status")
        snapshot = Snapshot(status.optString("title"), status.optString("display_state"), status.optDouble("position"), status.optDouble("duration"), status.optInt("volume", 50))
    }

    fun launch(block: suspend () -> Unit) {
        scope.launch {
            busy = true
            try { block() } catch (error: Exception) { message = error.message ?: "请求失败" } finally { busy = false }
        }
    }

    MaterialTheme {
        Scaffold { padding ->
            Column(Modifier.fillMaxSize().padding(padding).padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("MiniDLNA Controller", style = MaterialTheme.typography.headlineSmall)
                OutlinedTextField(host, { host = it }, label = { Text("桌面地址") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { launch { host = discoverRenderer(context) ?: host; message = "发现完成，确认桌面地址后输入配对码" } }, enabled = !busy) { Text("发现桌面") }
                    OutlinedTextField(code, { code = it.take(6) }, label = { Text("六位配对码") }, modifier = Modifier.weight(1f), singleLine = true)
                    Button(onClick = { launch { token = request("POST", "/api/pair", JSONObject().put("code", code), authorized = false).getString("token"); refresh(); message = "已连接" } }, enabled = !busy && code.length == 6) { Text("配对") }
                }
                Text(message)
                HorizontalDivider()
                Text(if (snapshot.title.isBlank()) snapshot.state else "${snapshot.title} · ${snapshot.state}", style = MaterialTheme.typography.titleMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { launch { request("POST", "/api/control", JSONObject().put("action", "play_pause")); refresh() } }, enabled = token.isNotBlank() && !busy) { Text("播放/暂停") }
                    Button(onClick = { launch { request("POST", "/api/control", JSONObject().put("action", "stop")); refresh() } }, enabled = token.isNotBlank() && !busy) { Text("停止") }
                    Button(onClick = { launch { request("POST", "/api/control", JSONObject().put("action", "next")); refresh() } }, enabled = token.isNotBlank() && !busy) { Text("下一首") }
                }
                OutlinedTextField(url, { url = it }, label = { Text("HTTP/HTTPS 音频 URL") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(title, { title = it }, label = { Text("曲目名称（可选）") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                Button(onClick = { launch { request("POST", "/api/playlist", JSONObject().put("url", url).put("title", title)); url = ""; title = ""; refresh() } }, enabled = token.isNotBlank() && url.startsWith("http") && !busy) { Text("加入播放列表") }
                LazyColumn(Modifier.weight(1f)) {
                    items(queue, key = { it.id }) { track ->
                        Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(track.title + if (track.artist.isBlank()) "" else " · ${track.artist}", Modifier.weight(1f))
                            TextButton(onClick = { launch { request("POST", "/api/playlist/${track.id}/select", JSONObject()); refresh() } }) { Text("播放") }
                            TextButton(onClick = { launch { request("POST", "/api/playlist/${track.id}/remove", JSONObject()); refresh() } }) { Text("移除") }
                        }
                    }
                }
                Button(onClick = { launch { refresh() } }, enabled = token.isNotBlank() && !busy, modifier = Modifier.fillMaxWidth()) { Text("刷新状态与列表") }
            }
        }
    }
}

private suspend fun discoverRenderer(context: Context): String? = withContext(Dispatchers.IO) {
    var lock: WifiManager.MulticastLock? = null
    try {
        val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        lock = wifi.createMulticastLock("MiniDLNA-SSDP").apply { setReferenceCounted(false); acquire() }
        DatagramSocket().use { socket ->
            socket.soTimeout = 1800
            socket.broadcast = true
            val query = "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n".toByteArray()
            socket.send(DatagramPacket(query, query.size, InetAddress.getByName("239.255.255.250"), 1900))
            val buffer = ByteArray(4096)
            val response = DatagramPacket(buffer, buffer.size)
            socket.receive(response)
            val text = String(response.data, 0, response.length)
            val location = text.lineSequence().firstOrNull { it.startsWith("LOCATION:", true) }?.substringAfter(':')?.trim() ?: return@withContext null
            val parsed = URL(location)
            "${parsed.protocol}://${parsed.host}:${parsed.port}"
        }
    } catch (_: Exception) { null } finally { if (lock?.isHeld == true) lock.release() }
}
