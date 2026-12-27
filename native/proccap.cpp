// proccap.exe <pid> <include|exclude>   錄音
// proccap.exe list                     列出目前有音訊工作階段的程式（每行：pid<TAB>exe 名稱）
// 用 Windows「單一程式聲音擷取」（Process Loopback，Win10 build 20348 / Win11 以上）
// 只錄某個程式（含它的子程式）的聲音，或錄「除了某程式以外」的聲音。
// 輸出到 stdout：16kHz、單聲道、16 位元 PCM。錯誤訊息寫到 stderr，回傳碼非 0。
#include <windows.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <audioclientactivationparams.h>
#include <audiopolicy.h>
#include <string>
#include <wrl/implements.h>
#include <cstdio>
#include <vector>
#include <deque>
#include <mutex>
#include <condition_variable>
#include <thread>
#include <fcntl.h>
#include <io.h>

using namespace Microsoft::WRL;

class Handler : public RuntimeClass<RuntimeClassFlags<ClassicCom>, FtmBase, IActivateAudioInterfaceCompletionHandler> {
public:
    HANDLE done = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    ComPtr<IAudioClient> client;
    HRESULT hr = E_FAIL;
    STDMETHOD(ActivateCompleted)(IActivateAudioInterfaceAsyncOperation* op) override {
        HRESULT act = E_FAIL;
        ComPtr<IUnknown> unk;
        hr = op->GetActivateResult(&act, &unk);
        if (SUCCEEDED(hr)) hr = act;
        if (SUCCEEDED(hr)) hr = unk.As(&client);
        SetEvent(done);
        return S_OK;
    }
};

static int fail(const char* what, HRESULT hr) {
    fprintf(stderr, "%s 0x%08lx\n", what, (unsigned long)hr);
    return 1;
}

static int list_sessions() {
    ComPtr<IMMDeviceEnumerator> en;
    if (FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&en)))) return 1;
    ComPtr<IMMDeviceCollection> devs;
    if (FAILED(en->EnumAudioEndpoints(eRender, DEVICE_STATE_ACTIVE, &devs))) return 1;
    UINT nd = 0; devs->GetCount(&nd);
    for (UINT d = 0; d < nd; d++) {
        ComPtr<IMMDevice> dev; if (FAILED(devs->Item(d, &dev))) continue;
        ComPtr<IAudioSessionManager2> mgr;
        if (FAILED(dev->Activate(__uuidof(IAudioSessionManager2), CLSCTX_ALL, nullptr, (void**)mgr.GetAddressOf()))) continue;
        ComPtr<IAudioSessionEnumerator> se; if (FAILED(mgr->GetSessionEnumerator(&se))) continue;
        int n = 0; se->GetCount(&n);
        for (int i = 0; i < n; i++) {
            ComPtr<IAudioSessionControl> c; if (FAILED(se->GetSession(i, &c))) continue;
            ComPtr<IAudioSessionControl2> c2; if (FAILED(c.As(&c2))) continue;
            DWORD pid = 0; c2->GetProcessId(&pid);
            if (!pid) continue;
            HANDLE ph = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
            if (!ph) continue;
            wchar_t path[MAX_PATH]; DWORD len = MAX_PATH;
            if (QueryFullProcessImageNameW(ph, 0, path, &len)) {
                std::wstring p(path, len);
                std::wstring name = p.substr(p.find_last_of(L"\\") + 1);
                char buf[MAX_PATH * 3];
                int m = WideCharToMultiByte(CP_UTF8, 0, name.c_str(), -1, buf, sizeof(buf), nullptr, nullptr);
                AudioSessionState st = AudioSessionStateInactive; c->GetState(&st);  // 第三欄：1＝正在播放
                if (m > 0) printf("%lu\t%s\t%d\n", (unsigned long)pid, buf, st == AudioSessionStateActive ? 1 : 0);
            }
            CloseHandle(ph);
        }
    }
    return 0;
}

int wmain(int argc, wchar_t** argv) {
    if (argc >= 2 && wcscmp(argv[1], L"list") == 0) {
        CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        return list_sessions();
    }
    if (argc < 3) { fprintf(stderr, "usage: proccap <pid> <include|exclude>\n"); return 2; }
    DWORD pid = (DWORD)_wtoi(argv[1]);
    bool include = wcscmp(argv[2], L"include") == 0;
    CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    _setmode(_fileno(stdout), _O_BINARY);

    AUDIOCLIENT_ACTIVATION_PARAMS ap = {};
    ap.ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK;
    ap.ProcessLoopbackParams.TargetProcessId = pid;
    ap.ProcessLoopbackParams.ProcessLoopbackMode =
        include ? PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE : PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE;
    PROPVARIANT pv = {};
    pv.vt = VT_BLOB;
    pv.blob.cbSize = sizeof(ap);
    pv.blob.pBlobData = (BYTE*)&ap;

    auto h = Make<Handler>();
    ComPtr<IActivateAudioInterfaceAsyncOperation> op;
    HRESULT hr = ActivateAudioInterfaceAsync(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK, __uuidof(IAudioClient), &pv, h.Get(), &op);
    if (FAILED(hr)) return fail("activate", hr);
    if (WaitForSingleObject(h->done, 10000) != WAIT_OBJECT_0) return fail("activate timeout", E_FAIL);
    if (FAILED(h->hr)) return fail("activate result", h->hr);

    // 先要 16k 單聲道；不行就用 48k 雙聲道自己轉
    bool down = false;
    WAVEFORMATEX wf = {};
    wf.wFormatTag = WAVE_FORMAT_PCM; wf.nChannels = 1; wf.nSamplesPerSec = 16000; wf.wBitsPerSample = 16;
    wf.nBlockAlign = 2; wf.nAvgBytesPerSec = 32000;
    DWORD flags = AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_EVENTCALLBACK;
    hr = h->client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM, 2000000, 0, &wf, nullptr);
    if (FAILED(hr)) {
        // 同一個 client 初始化失敗就要重新取得
        auto h2 = Make<Handler>();
        ComPtr<IActivateAudioInterfaceAsyncOperation> op2;
        hr = ActivateAudioInterfaceAsync(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK, __uuidof(IAudioClient), &pv, h2.Get(), &op2);
        if (FAILED(hr)) return fail("activate2", hr);
        WaitForSingleObject(h2->done, 10000);
        if (FAILED(h2->hr)) return fail("activate2 result", h2->hr);
        h = h2;
        wf.nChannels = 2; wf.nSamplesPerSec = 48000; wf.nBlockAlign = 4; wf.nAvgBytesPerSec = 192000;
        hr = h->client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 2000000, 0, &wf, nullptr);
        if (FAILED(hr)) return fail("initialize", hr);
        down = true;
    }
    HANDLE ev = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    hr = h->client->SetEventHandle(ev);
    if (FAILED(hr)) return fail("event", hr);
    ComPtr<IAudioCaptureClient> cap;
    hr = h->client->GetService(IID_PPV_ARGS(&cap));
    if (FAILED(hr)) return fail("service", hr);
    hr = h->client->Start();
    if (FAILED(hr)) return fail("start", hr);
    fprintf(stderr, "ok %s\n", down ? "48000x2" : "16000x1");
    fflush(stderr);

    // 收音不能被主程式拖慢：提高優先順序，輸出交給另一個執行緒（主程式忙的時候先排隊，最多約 30 秒）
    SetPriorityClass(GetCurrentProcess(), ABOVE_NORMAL_PRIORITY_CLASS);
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);
    std::mutex mu;
    std::condition_variable cv;
    std::deque<std::vector<short>> pend;
    size_t pendn = 0;
    std::thread([&] {
        for (;;) {
            std::vector<short> b;
            {
                std::unique_lock<std::mutex> lk(mu);
                cv.wait(lk, [&] { return !pend.empty(); });
                b = std::move(pend.front());
                pend.pop_front();
                pendn -= b.size();
            }
            if (fwrite(b.data(), 2, b.size(), stdout) != b.size() || fflush(stdout) != 0) ExitProcess(0);  // 主程式關了就結束
        }
    }).detach();

    std::vector<short> out;
    int phase = 0;
    for (;;) {
        WaitForSingleObject(ev, 200);
        UINT32 n = 0;
        while (SUCCEEDED(cap->GetNextPacketSize(&n)) && n > 0) {
            BYTE* data = nullptr; UINT32 frames = 0; DWORD fl = 0;
            if (FAILED(cap->GetBuffer(&data, &frames, &fl, nullptr, nullptr))) break;
            const short* s = (const short*)data;
            bool silent = (fl & AUDCLNT_BUFFERFLAGS_SILENT) != 0;
            if (!down) {
                out.assign(frames, 0);
                if (!silent) memcpy(out.data(), s, frames * 2);
            } else {  // 48k 雙聲道 → 16k 單聲道（每 3 點平均一次）
                out.clear();
                for (UINT32 i = 0; i < frames; i++) {
                    if (phase == 0) {
                        int acc = 0, cnt = 0;
                        for (UINT32 k = i; k < i + 3 && k < frames; k++) { if (!silent) acc += (s[2 * k] + s[2 * k + 1]) / 2; cnt++; }
                        out.push_back((short)(cnt ? acc / cnt : 0));
                    }
                    phase = (phase + 1) % 3;
                }
            }
            cap->ReleaseBuffer(frames);
            if (!out.empty()) {
                std::lock_guard<std::mutex> lk(mu);
                pendn += out.size();
                pend.push_back(out);
                while (pendn > 16000 * 30) { pendn -= pend.front().size(); pend.pop_front(); }
                cv.notify_one();
            }
        }
    }
}
