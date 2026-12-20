import { PathPickerRow, SettingRow, SettingsSection } from "../setting-controls"
import { SettingsButton as Button } from "@/components/settings/read-only-controls"
import { type LocalAsrModelsStatus } from "@/lib/api"
import { type SharedSettingsProps, type LocalModelSettingsProps } from "./types"
import { SelectSettingRow, SwitchSettingRow, AdvancedSettings, NumberSettingRow } from "./controls"
import { workflowDefaults } from "@/lib/workflow"
import { useAppAccess } from "@/hooks/use-app-access-context"
import { getProviderModels, getProviders, getRuntimeModelBindings } from "./registry-utils"
import { DeviceSettingRow } from "./device-setting-row"

export function AudioFlowControls({
  settings,
  updateSetting,
  saving,
  saved,
}: SharedSettingsProps) {
  const flow = String(settings.audio_processing_flow ?? "asr")
  const diarizationEnabled = workflowDefaults(settings).diarize

  return (
    <div>
      <SettingsSection
        title="处理方式"
        description="选择新任务默认使用的音频识别方式。"
      >
        <SelectSettingRow
          label="默认处理方式"
          value={flow}
          onChange={(value) => updateSetting("audio_processing_flow", value)}
        >
          <option value="asr">标准语音识别</option>
          <option value="moss">MOSS 一体化识别</option>
        </SelectSettingRow>
      </SettingsSection>

      {flow === "asr" ? (
        <SettingsSection
          title="说话人分离"
          description="为字幕片段添加 SPEAKER_XX 标签。模型路径在下面的「语音识别」里配置。"
        >
          <SwitchSettingRow
            label="启用说话人分离"
            checked={diarizationEnabled}
            onChange={(value) => updateSetting("pipeline_workflow", { ...workflowDefaults(settings), diarize: value })}
          />
        </SettingsSection>
      ) : null}

      {flow === "moss" ? (
        <SettingsSection
          title="MOSS"
          description="MOSS 保留为独立本地识别方式。"
        >
          <PathPickerRow
            label="C++ 引擎"
            settingKey="moss_cpp_binary_path"
            value={String(settings.moss_cpp_binary_path ?? "")}
            onSave={updateSetting}
            saving={saving}
            saved={saved}
            placeholder="moss-transcribe.exe"
            title="选择 MOSS C++ 引擎"
            pickerLabel="选择文件"
          />
          <PathPickerRow
            label="GGUF 模型"
            settingKey="moss_cpp_model_path"
            value={String(settings.moss_cpp_model_path ?? "")}
            onSave={updateSetting}
            saving={saving}
            saved={saved}
            placeholder="moss-transcribe-q5_k.gguf"
            title="选择 MOSS GGUF 模型"
            pickerLabel="选择文件"
          />
          <DeviceSettingRow
            component="moss_cpp"
            value={String(settings.moss_cpp_device ?? "auto")}
            onChange={(value) => updateSetting("moss_cpp_device", value)}
          />
          <AdvancedSettings>
            <NumberSettingRow label="CPU 线程" settingKey="moss_cpp_threads" fallback={8} {...{ settings, updateSetting, saving, saved }} />
            <NumberSettingRow label="最大输出" settingKey="moss_cpp_max_new_tokens" fallback={8192} {...{ settings, updateSetting, saving, saved }} />
            <NumberSettingRow label="分段时长（秒）" settingKey="moss_cpp_chunk_duration_sec" fallback={1200} {...{ settings, updateSetting, saving, saved }} />
            <NumberSettingRow label="分段重叠（秒）" settingKey="moss_cpp_chunk_overlap_sec" fallback={60} {...{ settings, updateSetting, saving, saved }} />
            <NumberSettingRow label="超时（秒）" settingKey="moss_cpp_timeout_sec" fallback={14400} {...{ settings, updateSetting, saving, saved }} />
          </AdvancedSettings>
        </SettingsSection>
      ) : null}
    </div>
  )
}

export function VocalSeparationControls({
  settings,
  updateSetting,
  saving,
  saved,
  detectLocalUvr,
  uvrDetecting,
  uvrDetection,
}: LocalModelSettingsProps) {
  const modelPaths = [
    ["UVR-MDX-NET-Inst_HQ_3", "uvr_mdx_inst_hq3_path"],
    ["1_HP-UVR", "uvr_hp_uvr_path"],
    ["UVR-DeNoise-Lite", "uvr_denoise_lite_path"],
    ["Kim_Vocal_2", "uvr_kim_vocal_2_path"],
    ["UVR-DeEcho-DeReverb", "uvr_deecho_dereverb_path"],
    ["htdemucs", "uvr_htdemucs_path"],
  ] as const
  const model = String(settings.uvr_model ?? "UVR-MDX-NET-Inst_HQ_3")

  return (
    <div>
      <SettingsSection
        title="模型"
        description="选择 UVR 模型并设置统一模型目录。"
      >
        <SelectSettingRow
          label="默认模型"
          value={model}
          onChange={(value) => updateSetting("uvr_model", value)}
        >
          {modelPaths.map(([model]) => <option key={model} value={model}>{model}</option>)}
        </SelectSettingRow>
        <PathPickerRow
          label="模型目录"
          settingKey="uvr_model_dir"
          value={String(settings.uvr_model_dir ?? "")}
          onSave={updateSetting}
          saving={saving}
          saved={saved}
          placeholder="UVR models 目录；留空时自动扫描"
          title="选择 UVR 模型目录"
          pickerLabel="选择文件夹"
        />
        <div className="flex flex-wrap items-center gap-3 settings-indent">
          <Button size="sm" variant="outline" onClick={detectLocalUvr} disabled={uvrDetecting} className="h-8">
            {uvrDetecting ? "检查中..." : "检查本机 UVR"}
          </Button>
          {uvrDetection ? <span className="text-xs text-muted-foreground">{uvrDetection}</span> : null}
        </div>
        <AdvancedSettings label="模型专用路径">
          {modelPaths.map(([model, settingKey]) => (
            <PathPickerRow
              key={settingKey}
              label={model}
              settingKey={settingKey}
              value={String(settings[settingKey] ?? "")}
              onSave={updateSetting}
              saving={saving}
              saved={saved}
              placeholder="可选：指定模型文件或目录"
              title={`选择 ${model} 模型`}
              pickerLabel="选择路径"
            />
          ))}
        </AdvancedSettings>
      </SettingsSection>

      <SettingsSection title="运行" description="配置人声分离使用的设备和长音频分段长度。">
        <DeviceSettingRow
          component={model.startsWith("UVR-MDX") ? "uvr" : "torch"}
          value={String(settings.uvr_device ?? "auto")}
          onChange={(value) => updateSetting("uvr_device", value)}
        />
        <NumberSettingRow label="分段时长（秒）" settingKey="uvr_chunk_duration_sec" fallback={300} {...{ settings, updateSetting, saving, saved }} />
      </SettingsSection>
    </div>
  )
}

function VadPath({ settings, updateSetting, saving, saved }: SharedSettingsProps) {
  return (
    <PathPickerRow
      label="VAD 模型"
      settingKey="sherpa_vad_model_path"
      value={String(settings.sherpa_vad_model_path ?? "")}
      onSave={updateSetting}
      saving={saving}
      saved={saved}
      placeholder="silero_vad.onnx"
      title="选择 Silero VAD ONNX 模型"
      pickerLabel="选择文件"
    />
  )
}

function AlignerControls({ settings, updateSetting, saving, saved }: SharedSettingsProps) {
  return (
    <>
      <PathPickerRow
        label="对齐模型"
        settingKey="qwen3_aligner_model_path"
        value={String(settings.qwen3_aligner_model_path ?? "")}
        onSave={updateSetting}
        saving={saving}
        saved={saved}
        placeholder="Qwen3-ForcedAligner-0.6B 本地目录"
        title="选择 Qwen3 ForcedAligner 模型目录"
        pickerLabel="选择文件夹"
      />
      <DeviceSettingRow component="torch" label="对齐设备"
        value={String(settings.aligner_device ?? "auto")}
        onChange={(value) => updateSetting("aligner_device", value)} />
    </>
  )
}

export function AsrSettingsControls({
  settings,
  updateSetting,
  saving,
  saved,
  sherpaStatus,
}: SharedSettingsProps & { sherpaStatus: LocalAsrModelsStatus | null }) {
  const { capabilities } = useAppAccess()
  const binding = getRuntimeModelBindings(settings).asr
  const provider = binding?.provider_id || String(settings.asr_provider ?? "llama_cpp")
  const remote = provider === "groq" || provider === "siliconflow"
  const registered = getProviders(settings).find((item) => item.id === provider)
  const models = registered ? getProviderModels(registered).filter((model) => model.enabled !== false && model.model_type === "asr") : []
  const model = binding?.model_id || (provider === "groq"
    ? settings.groq_asr_model ?? "whisper-large-v3-turbo"
    : settings.siliconflow_asr_model ?? "FunAudioLLM/SenseVoiceSmall")
  const key = provider === "groq" ? "groq_api_key" : "siliconflow_api_key"
  const installedCount = sherpaStatus?.models.filter((model) => model.installed && model.compatible).length ?? 0

  return (
    <div>
      <SettingsSection title="识别引擎" description="默认的识别服务和模型。">
        {settings.audio_processing_flow === "moss" && (
          <div className="flex flex-wrap items-center gap-2 rounded-md bg-muted/60 px-3 py-2 text-sm">
            <span>当前使用 MOSS。下方设置只对标准语音识别生效。</span>
            <Button size="sm" variant="outline" onClick={() => updateSetting("audio_processing_flow", "asr")}>
              切换到标准语音识别
            </Button>
          </div>
        )}
        <SelectSettingRow
          label="ASR 服务"
          value={provider}
          onChange={(value) => updateSetting("asr_provider", value)}
        >
          <option value="llama_cpp">llama.cpp（本地 Qwen3-ASR）</option>
          <option value="sherpa_onnx">Sherpa ONNX（本地）</option>
          {capabilities?.workflow_version !== 1 && <option value="groq">Groq · Whisper</option>}
          <option value="siliconflow">SiliconFlow · 硅基流动</option>
          {!remote && !["sherpa_onnx", "llama_cpp"].includes(provider) && (
            <option value={provider}>{registered?.name || provider}</option>
          )}
        </SelectSettingRow>

        {provider === "llama_cpp" ? (
          <>
            <PathPickerRow label="llama.cpp 引擎" settingKey="llama_cpp_binary_path"
              value={String(settings.llama_cpp_binary_path ?? "")} onSave={updateSetting}
              saving={saving} saved={saved} placeholder="llama-server.exe"
              title="选择 llama-server" pickerLabel="选择文件" />
            <PathPickerRow label="ASR 模型" settingKey="llama_asr_model_path"
              value={String(settings.llama_asr_model_path ?? "")} onSave={updateSetting}
              saving={saving} saved={saved} placeholder="Qwen3-ASR-0.6B-Q8_0.gguf"
              title="选择 Qwen3-ASR GGUF 模型" pickerLabel="选择文件" />
            <PathPickerRow label="音频编码器" settingKey="llama_asr_mmproj_path"
              value={String(settings.llama_asr_mmproj_path ?? "")} onSave={updateSetting}
              saving={saving} saved={saved} placeholder="mmproj-Qwen3-ASR-0.6B-Q8_0.gguf"
              title="选择与 ASR 模型配套的 mmproj" pickerLabel="选择文件" />
            <DeviceSettingRow component="llama_cpp" value={String(settings.llama_asr_device ?? "auto")}
              onChange={(value) => updateSetting("llama_asr_device", value)} />
            <NumberSettingRow label="分段并发数" settingKey="llama_asr_concurrency" fallback={8} {...{ settings, updateSetting, saving, saved }} />
            <AdvancedSettings>
              <NumberSettingRow label="分段输出上限" settingKey="llama_asr_max_new_tokens" fallback={512} {...{ settings, updateSetting, saving, saved }} />
              <NumberSettingRow label="请求超时（秒）" settingKey="llama_asr_timeout_sec" fallback={120} {...{ settings, updateSetting, saving, saved }} />
            </AdvancedSettings>
          </>
        ) : provider === "sherpa_onnx" ? (
          <>
            <SelectSettingRow
              label="默认模型"
              value={String(settings.sherpa_model_id ?? "qwen3-asr-0.6b-int8")}
              onChange={(value) => updateSetting("sherpa_model_id", value)}
            >
              <option value="qwen3-asr-0.6b-int8">Qwen3-ASR 0.6B INT8</option>
              <option value="qwen3-asr-1.7b-onnx">Qwen3-ASR 1.7B INT8</option>
              <option value="sensevoice-small-int8">SenseVoice Small INT8</option>
              <option value="paraformer-zh-int8">Paraformer Chinese INT8</option>
              <option value="whisper-small-multi-int8">Whisper Small Multilingual INT8</option>
            </SelectSettingRow>
            <div className="space-y-1 settings-indent text-xs text-muted-foreground">
              <p>{sherpaStatus ? `本地模型 ${installedCount}/${sherpaStatus.models.length} 可用` : "正在读取本地模型状态"}</p>
              {sherpaStatus?.models.map((model) => (
                <p key={model.id} className="flex items-center gap-2">
                  <span className={model.installed && model.compatible ? "text-emerald-600" : "text-muted-foreground"}>
                    {model.installed && model.compatible ? "●" : "○"}
                  </span>
                  <span>{model.display_name}</span>
                  <span>{model.installed && model.compatible ? "可用" : model.error || "待安装"}</span>
                </p>
              ))}
            </div>
            <PathPickerRow
              label="模型根目录"
              settingKey="sherpa_model_root"
              value={String(settings.sherpa_model_root ?? sherpaStatus?.model_root ?? "")}
              onSave={updateSetting}
              saving={saving}
              saved={saved}
              placeholder="sherpa-onnx 模型根目录"
              title="选择 sherpa-onnx 模型根目录"
              pickerLabel="选择文件夹"
            />
            <DeviceSettingRow
              component="sherpa_onnx"
              value={String(settings.sherpa_device ?? "auto")}
              onChange={(value) => updateSetting("sherpa_device", value)}
            />
          </>
        ) : remote ? (
          <>
            <SelectSettingRow label="语音识别模型" value={model}
              onChange={(next) => updateSetting(provider + "_asr_model", next)}>
              {!models.some((item) => item.model_id === model) && <option value={model}>{model}</option>}
              {models.map((item) => <option key={item.model_id} value={item.model_id}>{item.display_name || item.model_id}</option>)}
            </SelectSettingRow>
            <SettingRow label={provider === "groq" ? "Groq API Key" : "硅基流动 API Key"} settingKey={key}
              value={String(registered?.api_key || settings[key] || "")} masked
              placeholder="填写服务商提供的密钥" onSave={updateSetting} saving={saving} saved={saved} />
            <p className="text-xs leading-5 text-muted-foreground">
              需要识别时，音频将分段上传到 {provider === "groq" ? "Groq" : "硅基流动"}。
              {provider === "groq" ? "默认每段 5 分钟，使用接口返回的时间戳。" : "默认每段最多 30 秒。分段越长，上传次数越少。接口只返回文字时，每段只有一个时间范围。"}
              遇到限流会自动重试。失败后从断点继续可复用已识别的片段。
            </p>
            {provider === "siliconflow" && (
              <>
                <NumberSettingRow label="最大分段（秒）" settingKey="siliconflow_asr_max_chunk_sec"
                  fallback={30} {...{ settings, updateSetting, saving, saved }} />
                <SelectSettingRow label="上传切分" value={settings.siliconflow_asr_chunk_strategy ?? "ffmpeg"}
                  onChange={(value) => updateSetting("siliconflow_asr_chunk_strategy", value)}>
                  <option value="ffmpeg">固定时长</option>
                  <option value="auto">优先按停顿切分</option>
                  <option value="vad">只上传语音段</option>
                </SelectSettingRow>
                {settings.siliconflow_asr_chunk_strategy && settings.siliconflow_asr_chunk_strategy !== "ffmpeg" && (
                  <>
                    <VadPath {...{ settings, updateSetting, saving, saved }} />
                    <p className="text-xs leading-5 text-muted-foreground">
                      {settings.siliconflow_asr_chunk_strategy === "auto"
                        ? "使用本地 VAD 查找停顿，保留完整音频。模型不可用时按固定时长切分。"
                        : "本地 VAD 会跳过静音，可能增加上传次数或漏掉较轻的声音。"}
                    </p>
                  </>
                )}
                <SelectSettingRow label="字幕时间" value={settings.siliconflow_asr_timestamp_mode ?? "auto"}
                  onChange={(value) => updateSetting("siliconflow_asr_timestamp_mode", value)}>
                  <option value="auto">优先使用接口时间，否则按上传片段</option>
                  <option value="qwen_forced">本地 Qwen3 强制对齐</option>
                </SelectSettingRow>
                {settings.siliconflow_asr_timestamp_mode === "qwen_forced" && (
                  <>
                    <AlignerControls {...{ settings, updateSetting, saving, saved }} />
                    <SettingRow label="对齐语言" settingKey="siliconflow_asr_language"
                      value={settings.siliconflow_asr_language ?? ""} placeholder="如 zh、en、ja"
                      onSave={updateSetting} saving={saving} saved={saved} />
                    <p className="text-xs leading-5 text-muted-foreground">
                      识别后在执行电脑上加载对齐模型，每段最多 300 秒。纯 API 任务使用固定时长，跳过本地对齐。
                    </p>
                  </>
                )}
              </>
            )}
            <AdvancedSettings>
              <SettingRow label="API 地址" settingKey={provider + "_api_base"}
                value={String(registered?.api_base ?? settings[provider + "_api_base"] ?? "")}
                onSave={updateSetting} saving={saving} saved={saved} />
              {provider === "groq" && (
                <NumberSettingRow label="最大分段（秒）" settingKey="groq_asr_max_chunk_sec"
                  fallback={300} {...{ settings, updateSetting, saving, saved }} />
              )}
              <NumberSettingRow label="超时（秒）" settingKey={provider + "_asr_timeout_sec"}
                fallback={120} {...{ settings, updateSetting, saving, saved }} />
            </AdvancedSettings>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">当前使用自定义接口的 {binding?.model_id}。可在「各步骤的模型」中切换，在「模型服务商」中编辑地址和密钥。</p>
        )}
      </SettingsSection>

      {provider === "sherpa_onnx" || provider === "llama_cpp" ? (
        <>
          <SettingsSection title="时间戳" description="选择字幕时间戳来源。Qwen3 ForcedAligner 仅在强制对齐模式下加载。">
            <SelectSettingRow
              label="时间戳模式"
              value={String(settings.asr_timestamp_mode ?? "auto")}
              onChange={(value) => updateSetting("asr_timestamp_mode", value)}
            >
              <option value="auto">自动</option>
              {provider === "sherpa_onnx" ? <option value="native">模型原生时间戳</option> : null}
              <option value="vad">VAD 分段时间戳</option>
              <option value="qwen_forced">Qwen3 ForcedAligner</option>
            </SelectSettingRow>
            <VadPath {...{ settings, updateSetting, saving, saved }} />
            <AlignerControls {...{ settings, updateSetting, saving, saved }} />
            <AdvancedSettings>
              <SelectSettingRow
                label="切分策略"
                value={String(settings.sherpa_chunk_strategy ?? "vad")}
                onChange={(value) => updateSetting("sherpa_chunk_strategy", value)}
              >
                <option value="vad">VAD</option>
                <option value="fixed">固定时长</option>
              </SelectSettingRow>
              {provider === "sherpa_onnx" ? <NumberSettingRow label="CPU 线程" settingKey="sherpa_num_threads" fallback={4} {...{ settings, updateSetting, saving, saved }} /> : null}
              <NumberSettingRow label="最大分段（秒）" settingKey="sherpa_max_chunk_sec" fallback={30} {...{ settings, updateSetting, saving, saved }} />
              {provider === "sherpa_onnx" ? <SwitchSettingRow
                label="调试日志"
                checked={Boolean(settings.sherpa_debug ?? false)}
                onChange={(value) => updateSetting("sherpa_debug", value)}
              /> : null}
            </AdvancedSettings>
          </SettingsSection>

          <SettingsSection title="说话人模型" description="配置 pyannote 本地模型。开关在上面的「音频流程」里。">
            <DeviceSettingRow component="torch" label="分离设备"
              value={String(settings.pyannote_device || "auto")}
              onChange={(value) => updateSetting("pyannote_device", value)} />
            <PathPickerRow
              label="说话人分离"
              settingKey="pyannote_model_path"
              value={String(settings.pyannote_model_path ?? "")}
              onSave={updateSetting}
              saving={saving}
              saved={saved}
              placeholder="pyannote-speaker-diarization-3.1 本地目录"
              title="选择 pyannote diarization 模型目录"
              pickerLabel="选择文件夹"
            />
            <PathPickerRow
              label="语音分段"
              settingKey="pyannote_segmentation_path"
              value={String(settings.pyannote_segmentation_path ?? "")}
              onSave={updateSetting}
              saving={saving}
              saved={saved}
              placeholder="pyannote-segmentation-3.0 本地目录"
              title="选择 pyannote segmentation 模型目录"
              pickerLabel="选择文件夹"
            />
            <PathPickerRow
              label="Embedding"
              settingKey="pyannote_embedding_path"
              value={String(settings.pyannote_embedding_path ?? "")}
              onSave={updateSetting}
              saving={saving}
              saved={saved}
              placeholder="pyannote_wespeaker-voxceleb-resnet34-LM 本地目录"
              title="选择 pyannote embedding 模型目录"
              pickerLabel="选择文件夹"
            />
            <AdvancedSettings>
              <SettingRow label="HF Proxy" settingKey="hf_proxy" value={String(settings.hf_proxy ?? "")} onSave={updateSetting} saving={saving} saved={saved} masked placeholder="留空时使用系统代理" />
              <SettingRow label="HF Token" settingKey="hf_token" value={String(settings.hf_token ?? "")} onSave={updateSetting} saving={saving} saved={saved} masked />
              <NumberSettingRow label="分离批量" settingKey="diarization_batch_size" fallback={16} {...{ settings, updateSetting, saving, saved }} />
            </AdvancedSettings>
          </SettingsSection>
        </>
      ) : null}
    </div>
  )
}

export function LocalLlmSettingsControls({ settings, updateSetting, saving, saved }: SharedSettingsProps) {
  const engine = String(settings.local_llm_engine ?? "transformers")

  return (
    <div>
      <SettingsSection title="运行时" description="选择本地 LLM 推理引擎、显示名称和运行设备。">
        <SelectSettingRow label="推理引擎" value={engine} onChange={(value) => updateSetting("local_llm_engine", value)}>
          <option value="llama_cpp">llama.cpp · GGUF</option>
          <option value="transformers">Transformers · Hugging Face</option>
        </SelectSettingRow>
        <SettingRow label="名称" settingKey="local_llm_name" value={String(settings.local_llm_name ?? "Local LLM")} onSave={updateSetting} saving={saving} saved={saved} />
        <DeviceSettingRow component={engine === "llama_cpp" ? "llama_cpp" : "transformers"}
          value={String(settings.local_llm_device ?? "auto")}
          onChange={(value) => updateSetting("local_llm_device", value)} />
        {engine === "llama_cpp" ? (
          <div className="settings-indent">
            <Button
              size="sm"
              variant="outline"
              onClick={() => updateSetting("runtime_model_bindings", {
                ...getRuntimeModelBindings(settings),
                vision: {
                  provider_id: "local",
                  model_id: String(settings.local_llm_name || "Local LLM"),
                  capability: "vision",
                },
              })}
              className="h-8"
            >
              设为图文理解
            </Button>
          </div>
        ) : null}
      </SettingsSection>

      <SettingsSection title="模型文件" description="用完整路径指定推理程序、模型和多模态投影文件（mmproj）。">
        {engine === "llama_cpp" ? (
          <PathPickerRow label="llama.cpp" settingKey="llama_cpp_binary_path" value={String(settings.llama_cpp_binary_path ?? "")} onSave={updateSetting} saving={saving} saved={saved} placeholder="llama-server.exe" title="选择 llama.cpp 可执行文件" pickerLabel="选择文件" />
        ) : null}
        <PathPickerRow
          label="模型路径"
          settingKey="local_llm_model_path"
          value={String(settings.local_llm_model_path ?? "")}
          onSave={updateSetting}
          saving={saving}
          saved={saved}
          placeholder={engine === "llama_cpp" ? "GGUF 模型文件" : "Hugging Face 模型目录"}
          title={engine === "llama_cpp" ? "选择 GGUF 模型" : "选择 Hugging Face 模型目录"}
          pickerLabel={engine === "llama_cpp" ? "选择文件" : "选择文件夹"}
        />
        {engine === "llama_cpp" ? (
          <PathPickerRow label="mmproj" settingKey="local_llm_mmproj_path" value={String(settings.local_llm_mmproj_path ?? "")} onSave={updateSetting} saving={saving} saved={saved} placeholder="多模态投影 GGUF" title="选择多模态投影文件" pickerLabel="选择文件" />
        ) : (
          <SelectSettingRow label="数据类型" value={String(settings.local_llm_dtype ?? "bfloat16")} onChange={(value) => updateSetting("local_llm_dtype", value)}>
            <option value="auto">自动</option>
            <option value="bfloat16">bfloat16</option>
            <option value="float16">float16</option>
            <option value="float32">float32</option>
          </SelectSettingRow>
        )}
      </SettingsSection>

      <SettingsSection title="高级设置" description="控制上下文、生成长度和模型进程保活时间。">
        {engine === "llama_cpp" ? (
          <SwitchSettingRow
            label="分析与总结启用思考"
            checked={Boolean(settings.local_llm_thinking ?? false)}
            onChange={(value) => updateSetting("local_llm_thinking", value)}
          />
        ) : null}
        <NumberSettingRow label="每路上下文长度" settingKey="local_llm_n_ctx" fallback={16384} {...{ settings, updateSetting, saving, saved }} />
        {engine === "llama_cpp" ? <NumberSettingRow label="GPU 层" settingKey="local_llm_n_gpu_layers" fallback={-1} {...{ settings, updateSetting, saving, saved }} /> : null}
        {engine === "llama_cpp" ? <NumberSettingRow label="批大小" settingKey="local_llm_n_batch" fallback={512} {...{ settings, updateSetting, saving, saved }} /> : null}
        <NumberSettingRow label="并发槽位（1–8）" settingKey="local_llm_concurrency" fallback={2} {...{ settings, updateSetting, saving, saved }} />
        <NumberSettingRow label="最大输出" settingKey="local_llm_max_new_tokens" fallback={4096} {...{ settings, updateSetting, saving, saved }} />
        <NumberSettingRow label="超时（秒）" settingKey="local_llm_timeout_sec" fallback={300} {...{ settings, updateSetting, saving, saved }} />
        <NumberSettingRow label="保活（秒）" settingKey="local_llm_keepalive_sec" fallback={600} {...{ settings, updateSetting, saving, saved }} />
      </SettingsSection>
    </div>
  )
}
