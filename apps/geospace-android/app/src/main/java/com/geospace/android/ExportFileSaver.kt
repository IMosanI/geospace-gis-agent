package com.geospace.android

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import androidx.core.content.FileProvider
import java.io.File
import java.io.FileOutputStream

data class SavedExport(
    val uri: Uri,
    val displayPath: String,
    val mimeType: String,
    val sizeBytes: Int
)

object ExportFileSaver {
    private const val MAX_EXPORT_BYTES = 32 * 1024 * 1024

    fun saveBase64Export(
        context: Context,
        rawFilename: String,
        rawMimeType: String,
        base64Data: String
    ): SavedExport {
        val safeName = PairingConfig.sanitizeFileName(rawFilename)
        val mimeType = rawMimeType.trim().ifEmpty { "application/octet-stream" }
        val payload = base64Data.substringAfter(";base64,", base64Data).trim()
        val bytes = try {
            Base64.decode(payload, Base64.DEFAULT)
        } catch (_: IllegalArgumentException) {
            throw IllegalArgumentException("导出数据 Base64 解码失败")
        }
        if (bytes.size > MAX_EXPORT_BYTES) {
            throw IllegalArgumentException("导出文件超过 32 MiB 限制")
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val resolver = context.contentResolver
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, safeName)
                put(MediaStore.Downloads.MIME_TYPE, mimeType)
                put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/GeoSpace")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("无法创建系统下载文件")
            try {
                resolver.openOutputStream(uri)?.use { out ->
                    out.write(bytes)
                } ?: throw IllegalStateException("无法写入系统下载目录")
                val clearPending = ContentValues().apply {
                    put(MediaStore.Downloads.IS_PENDING, 0)
                }
                resolver.update(uri, clearPending, null, null)
                return SavedExport(
                    uri = uri,
                    displayPath = "Download/GeoSpace/$safeName",
                    mimeType = mimeType,
                    sizeBytes = bytes.size
                )
            } catch (err: Exception) {
                try { resolver.delete(uri, null, null) } catch (_: Exception) {}
                throw err
            }
        }

        val baseDir = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: context.filesDir
        val outDir = File(baseDir, "GeoSpace").apply { mkdirs() }
        val outFile = File(outDir, safeName)
        FileOutputStream(outFile).use { it.write(bytes) }
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", outFile)
        return SavedExport(
            uri = uri,
            displayPath = "GeoSpace/$safeName",
            mimeType = mimeType,
            sizeBytes = bytes.size
        )
    }
}
