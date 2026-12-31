# 即時繁中字幕 電腦版（Windows）

電腦正在播放的**任何聲音**（瀏覽器、PotPlayer、VLC、LINE 通話、遊戲…）自動上**台灣繁體中文字幕**。

- 辨識：[SenseVoice](https://github.com/FunAudioLLM/SenseVoice)（透過 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)），中／英／日／韓／粵，自動判斷語言；其他語言（法、德、西、俄、越、泰、印尼…）用 Whisper small 多語言模型
- **台語**：聯發科創新基地 [Breeze-ASR-26](https://huggingface.co/MediaTek-Research/Breeze-ASR-26)（Whisper large-v2 微調），聽台語直接寫成中文字，可夾雜華語；選「台語」時才下載（約 1.6GB），建議 8 核心以上的電腦
- 有獨立顯示卡（6GB 以上）時，韓文、日文會再用 [Cohere Transcribe 2.0 nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano)（Apache 2.0）重聽一次，比較不會聽錯
- 中文用 [Qwen3-ASR 0.6B zh-TW](https://huggingface.co/Maxkuo/Qwen3-ASR-0.6B-zh-TW)（CC BY-SA 4.0，Maxkuo 微調）重聽，台灣口音較準（8 核心、記憶體 12GB 以上才啟用）
- 翻譯：[Gemma 4](https://huggingface.co/google/gemma-4-E4B-it)（Apache 2.0）參考前幾句翻成口語，沒說完的半句會接起來重翻；有獨立顯示卡就優先用顯示卡（Vulkan，NVIDIA／AMD／Intel Arc）依顯示記憶體選 12B／E4B／E2B，試翻太慢會自動換較輕的模型或 CPU；沒有顯示卡用 E2B（記憶體 16GB 以上），成語俗語換成中文的講法；記憶體較少或遊戲模式用騰訊 [Hy-MT3](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF)。備援 Meta [NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M)（CTranslate2 int8），20 多種語言 → 繁中，再用 OpenCC 轉台灣用語
- **反過來翻成韓文**：主畫面「翻譯方向」切到「翻成韓文」，就會聽中文（夾雜英文也可以）出韓文字幕；介面可以切換成韓文，韓文 Windows 第一次開啟會自動設好
- 中文聽錯的同音字（各地口音）會依遊戲用語和自訂詞庫的名字修正；翻成韓文時整句改用 [FireRedASR2](https://huggingface.co/FireRedTeam/FireRedASR2-AED)（Apache 2.0）辨識，各地口音較準。讀音表與常用詞整理自 pypinyin、jieba（皆為 MIT 授權）
- **讀畫面字幕**：影片本身有字幕（YouTube CC、遊戲字幕）時，直接讀字幕文字（[RapidOCR](https://github.com/RapidAI/RapidOCR)）再翻譯，可自動找字幕位置或手動框選
- 全部在電腦上執行，不上傳、免費、不限次數
- 一次一句、一定一行，可中文＋原文雙語；三種字型、字級、底色、點擊穿透
- 快捷鍵 **Ctrl + Alt + Z** 開／關字幕；工作列「字」圖示
- 字幕紀錄可匯出 TXT／SRT

## 使用

1. 到 [Releases](../../releases/latest) 下載 `LiveSubtitlePC.zip`，解壓縮後執行 `LiveSubtitle.exe`
2. 按「下載並開始字幕」（約 1.9～5.2GB，依電腦規格，只需要一次），下載好會自動開始
3. 選聽到的語言；之後按 Ctrl + Alt + Z 開／關字幕

之後更新：下載 `LiveSubtitle-Update.exe` 執行就好，只會換掉有改過的檔案，設定和模型都保留。

> Windows 可能跳出「Windows 已保護您的電腦」：按「其他資訊 → 仍要執行」（本程式未購買程式碼簽章）。

## 授權

程式碼 GPLv3。簡繁字典來自 OpenCC（Apache 2.0）。SenseVoice 模型依其授權；Breeze-ASR-26 依其授權（本專案只轉成 CTranslate2 格式）；NLLB-200 模型為 CC-BY-NC 4.0（**限非商業使用**），模型於第一次使用時另行下載，不包含在本程式內。© 2026 steve19860004（原作者）。本專案為修改版。
