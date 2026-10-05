# 视频字幕生成与翻译工具

基于 ASR + LLM 的桌面工具(PySide6):从视频中提取音轨,转写为带 word 级时间戳的文本,由 LLM 断句和翻译,
最终输出时间轴完全一致的原文/译文 SRT 以及全文 transcript。

## 流程

1. **提取音频**:调用本机 ffmpeg 将视频声轨转为 Opus/ogg(16 kHz 单声道;按时长自适应码率 16–128 kbps,文件控制在约 24 MB 内;超过约 5 小时才会分片)。
2. **ASR 转写**:通过 OpenRouter 调用 `microsoft/mai-transcribe-2`,获得 word 级时间戳和说话人标签。
3. **术语表**:LLM 从转写文本中提取人名/术语(双语对照:原文、译文、备注),用户可编辑、存盘、再次加载。
   非空的原文列会作为 keyword biasing(`phraseList`)用于重新转写。
4. **LLM 断句**:LLM 只输出 word id 的分组,文本和时间戳由程序按 id 拼接,LLM 出错(漏词、重复、越界)也不会造成错位。
5. **人工调整断句**:按句染色显示,拖拽分割线以 word 为粒度调整;双击单词新增分割线,双击分割线删除。
   单击单词块选中(←/→ 移动),Delete/Backspace 删除该块,回车编辑、再按回车确认(Esc 取消,改成空等同删除)。
   改字不影响译文;删词导致整句消失时译文会被清空,需重新翻译。
6. **翻译**:逐句翻译,语序跟随原文、语气贴近原文、不提前透露下半句;LLM 上下文包含全文转写和术语表。
7. **导出**:`<名称>.src.srt`、`<名称>.tgt.srt`(时间轴一致)、`<名称>.src.txt`、`<名称>.tgt.txt`。
   一句内有多位说话人时写作 `-内容A -内容B`,译文保持同样结构。

ASR 结果和 LLM 响应都按请求内容缓存在 `cache/`,重复运行不会再次请求在线服务;
手动编辑的断句和译文也会自动保存,重启后恢复。

## 工程文件

ASR 结果、断句、译文和术语表可以保存为本地工程文件(普通 JSON,无特殊后缀),通过菜单“工程”操作:
打开(Ctrl+O)、保存(Ctrl+S)、另存为(Ctrl+Shift+S,默认名 `<视频名>.project.json`)。
工程一旦绑定了文件,若“设置”中开启了“自动保存”(默认开启),断句、翻译、编辑译文后以及关闭窗口时会自动写回;
关闭后只能手动保存。

```json
{
  "version": 1, "updated": "...", "video": "路径", "source_lang": "en", "target_lang": "zh",
  "words": [{"id": 0, "text": "Hi", "start": 0.0, "end": 0.4, "speaker": 0}],
  "breaks": [0, 12, 30],            // 每句起始的 word 序号,升序且含 0
  "translations": ["…", "…", "…"],  // 与句子一一对应,空列表 = 未翻译/已过期
  "glossary": [{"src": "…", "tgt": "…", "note": "…"}]
}
```

(实际文件不含注释。)加载时会丢弃非法断句点;译文条数与句数不符则视为过期并清空;
视频路径失效时会尝试工程文件所在目录中的同名文件。格式见 `vtt/project.py`。

## 使用

依赖由 uv 管理:

```
uv sync
uv run python main.py
```

### 配置

- `apikey.json`(已被 git 忽略,密钥只存放于此):

  ```json
  { "asr_api_key": "OpenRouter key", "llm_api_key": "LLM 服务的 key" }
  ```

  也可用环境变量 `VTT_ASR_API_KEY`、`VTT_LLM_API_KEY` 覆盖。
- GUI 的“设置”页(保存为 `config.json`,已被 git 忽略):ffmpeg 安装目录、ASR URL 与模型、
  LLM 的 API URL 与模型 ID(OpenAI 格式)、源语言(留空自动检测)、目标语言、是否启用说话人分离、是否自动保存工程、导出时是否闭合小间隙及阈值(默认开启、0.2 秒)。
  默认值见 `vtt/config.py`。
- “ASR 额外请求参数”是合并进请求体的 JSON。OpenRouter 对该模型的顶层 `diarize`/`keyterms` 会返回 400,
  所以说话人分离、术语偏置、`transcribeStyle` 均通过 `provider.options.azure` 透传。

### 提示词

所有发给 LLM 的提示词集中在根目录的 `prompts.toml`,直接编辑保存即可,下次点击对应按钮时生效。
文件内注释列出了每条可用的 `{占位符}`。LLM 缓存按完整提示词计算,改动后相关请求会自动重新调用。

### 操作顺序

选择视频 → 1 提取音频并转写 → 2 提取术语(编辑后可保存)→ 再点 1 用术语重新转写(可选,重置断句和译文)
→ 3 LLM 断句(可拖拽调整)→ 4 翻译(可在“译文”页直接修改)→ 5 导出。

点击 1/3/4 会覆盖已有结果:若检测到你手动改过相关内容(自程序上次生成后动过字词、断句或译文;改了又改回去也算,宁可多问一次),会先弹窗二次确认。
覆盖范围:1 = 原文字词、断句、译文;3 = 断句、译文;4 = 译文。2 只往术语表追加,不会覆盖。
打开工程文件后,程序无从得知哪些是人工修改,非空内容一律视为已编辑。

## 结构

```
main.py                  GUI 入口
prompts.toml             全部 LLM 提示词
vtt/config.py            设置与密钥
vtt/prompts.py           提示词加载
vtt/audio.py             ffmpeg 提取音频
vtt/asr.py               OpenRouter ASR 请求与解析
vtt/glossary.py          术语表提取与存取
vtt/segment.py           LLM 断句(按 word id)
vtt/translate.py         翻译
vtt/project.py           工程文件(JSON)读写
vtt/export.py            SRT / transcript 输出
vtt/cache.py, llm.py     缓存与 OpenAI 兼容客户端
vtt/gui/                 界面(断句视图、设置、主窗口)
scripts_e2e.py           无界面端到端测试脚本
tests/                   单元测试(uv run pytest)
```
