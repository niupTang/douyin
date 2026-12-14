# 在剪辑成片中查看 Codex 导出

本机导出并验收 MP4 后，用 `scripts/sync_codex_video.py` 将成片、封面、字幕和剪辑问题登记到 Sunbird。工作台打开「剪辑成片」即可选版本和按问题时间跳播。

```sh
python3 scripts/sync_codex_video.py --video /path/to/video.mp4 --base-dir /path/to/sunbird-data
```

`--base-dir` 取运行中的 Sunbird 后端数据目录，与 `SAU_BASE_DIR` 一致。命令要求 MP4 旁有同名 `video.workbench.json`，也可用 `--manifest` 指定。Codex 可以在完整解码验收成功后自动调用该命令。

```json
{
  "projectId": "video-project",
  "versionId": "first-edit",
  "title": "作品标题",
  "versionLabel": "第一版",
  "engine": "openfilm",
  "cover": "cover.png",
  "subtitle": "video.srt",
  "issues": []
}
```

同一项目沿用 `projectId`，有新改动时使用新 `versionId`。同一版本重复登记会复用既有记录。问题字段包括 `id`、`title`、`description`、`startMs`、`endMs`、`status` 和 `severity`。同步在本机保存原始 MP4，同时生成浏览器预览和 WebVTT 字幕。
