// Private x64 pipe worker for the pinned whisper.cpp build. No model downloads or audio files.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <whisper.h>
#include <ggml-backend.h>

#include <algorithm>
#include <atomic>
#include <climits>
#include <cstdint>
#include <cstring>
#include <memory>
#include <string>
#ifdef LOCAL_DICTATION_VULKAN
#include <vulkan/vulkan.h>
#include <vector>
#endif

static_assert(sizeof(float) == 4 && sizeof(void *) == 8);

// Win32 pipe I/O keeps the little-endian frames binary even with a redirected console.
static bool transfer(HANDLE pipe, void *data, size_t size, bool write) {
    auto *p = static_cast<unsigned char *>(data);
    while (size) {
        const auto chunk = static_cast<DWORD>(std::min<size_t>(size, 1024 * 1024));
        DWORD done = 0;
        if (!(write ? WriteFile(pipe, p, chunk, &done, nullptr)
                    : ReadFile(pipe, p, chunk, &done, nullptr)) || !done) return false;
        p += done;
        size -= done;
    }
    return true;
}

static bool disconnected(void *input) {
    return !PeekNamedPipe(input, nullptr, 0, nullptr, nullptr, nullptr);
}

#ifdef LOCAL_DICTATION_VULKAN
// This variant links whisper.cpp statically. Select the AMD adapter before ggml
// initializes its registry. Allow another vendor only in an explicit test run.
static bool select_vulkan_adapter(bool allow_other) {
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_2;
    VkInstanceCreateInfo info{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    info.pApplicationInfo = &app;
    VkInstance instance;
    if (vkCreateInstance(&info, nullptr, &instance) != VK_SUCCESS) return false;
    uint32_t count = 0;
    int best = -1;
    uint32_t index = 0;
    if (vkEnumeratePhysicalDevices(instance, &count, nullptr) == VK_SUCCESS && count) {
        std::vector<VkPhysicalDevice> devices(count);
        if (vkEnumeratePhysicalDevices(instance, &count, devices.data()) == VK_SUCCESS) {
            for (uint32_t i = 0; i < count; ++i) {
                VkPhysicalDeviceProperties props{};
                vkGetPhysicalDeviceProperties(devices[i], &props);
                const bool amd = props.vendorID == 0x1002;
                const bool discrete = props.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU;
                if ((!amd && !allow_other) || props.apiVersion < VK_API_VERSION_1_2 ||
                    (!discrete && props.deviceType != VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU)) continue;
                const int score = 2 * amd + discrete;
                if (score > best) {
                    best = score;
                    index = i;
                }
            }
        }
    }
    vkDestroyInstance(instance, nullptr);
    return best >= 0 && _putenv_s("GGML_VK_VISIBLE_DEVICES", std::to_string(index).c_str()) == 0;
}
#define LOAD(dll, name) (&name)
#else
template<class Function>
static Function resolve(HMODULE dll, const char *name) {
    auto address = GetProcAddress(dll, name);
    if (!address) throw ERROR_PROC_NOT_FOUND;
    return reinterpret_cast<Function>(address);
}

#define LOAD(dll, name) resolve<decltype(&name)>(dll, #name)
#endif

// The pinned library can report failed GPU initialization and still create a CPU context.
static std::atomic_bool init_error{false};
static void quiet_log(ggml_log_level level, const char *, void *) {
    if (level == GGML_LOG_LEVEL_ERROR) init_error = true;
}

int wmain(int argc, wchar_t **argv) try {
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX);
    const auto input = GetStdHandle(STD_INPUT_HANDLE);
    const auto output = GetStdHandle(STD_OUTPUT_HANDLE);
    if (disconnected(input) || GetFileType(output) != FILE_TYPE_PIPE) return 1;

#ifdef LOCAL_DICTATION_VULKAN
    const bool allow_other = argc == 3 && std::wcscmp(argv[2], L"--test-vulkan") == 0;
    if ((argc != 2 && !allow_other) || !SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32) ||
        !LoadLibraryExW(L"vulkan-1.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32)) return 2;
    if (!select_vulkan_adapter(allow_other)) return 3;
    whisper_log_set(quiet_log, nullptr);
    auto device = ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_GPU);
    if (!device) device = ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_IGPU);
    if (!device || std::strncmp(ggml_backend_dev_name(device), "Vulkan", 6)) return 3;
    const auto size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, argv[1], -1, nullptr, 0, nullptr, nullptr);
    std::string model(size, '\0');
    if (!size || !WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, argv[1], -1,
                                     model.data(), size, nullptr, nullptr)) return 4;
    const char *model_path = model.c_str();
#else
    if (argc != 2 || !SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS)
                  || !AddDllDirectory(argv[1])) return 1;
    // All modules remain loaded until exit. Load only the named plugins, never scan PATH.
    const auto whisper = LoadLibraryExW(L"whisper.dll", nullptr,
        LOAD_LIBRARY_SEARCH_APPLICATION_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    const auto ggml = GetModuleHandleW(L"ggml.dll");
    const auto base = GetModuleHandleW(L"ggml-base.dll");
    if (!whisper || !ggml || !base) return 2;
    LOAD(whisper, whisper_log_set)(quiet_log, nullptr);
    const auto load = LOAD(ggml, ggml_backend_load);
    if (!load("ggml-cuda.dll")) return 3;
    const auto device = LOAD(ggml, ggml_backend_dev_by_type)(GGML_BACKEND_DEVICE_TYPE_GPU);
    if (!device || std::strcmp(LOAD(base, ggml_backend_dev_name)(device), "CUDA0") != 0) return 3;
    // The library checks the CPU plugin's instruction-set score before registration.
    if (!load("ggml-cpu-alderlake.dll") && !load("ggml-cpu-x64.dll")) return 4;
    const char *model_path = "model.bin";
#endif

    auto config = LOAD(whisper, whisper_context_default_params)();
    config.use_gpu = true;
    config.gpu_device = 0;
    config.flash_attn = true;
    init_error = false;
    const auto release = LOAD(whisper, whisper_free);
    std::unique_ptr<whisper_context, decltype(&whisper_free)> context(
        LOAD(whisper, whisper_init_from_file_with_params)(model_path, config), release);
    if (!context || init_error) return 5;

    const auto lang_id = LOAD(whisper, whisper_lang_id);
    const auto transcribe = LOAD(whisper, whisper_full);
    const auto segments = LOAD(whisper, whisper_full_n_segments);
    const auto segment_text = LOAD(whisper, whisper_full_get_segment_text);
    auto params = LOAD(whisper, whisper_full_default_params)(WHISPER_SAMPLING_GREEDY);
    params.n_threads = 8;
    params.greedy.best_of = 1;
    params.beam_search.beam_size = 1;
    params.temperature = params.temperature_inc = 0;
    params.translate = params.detect_language = false;
    params.no_context = true;
    params.carry_initial_prompt = params.no_timestamps = false;
    params.print_progress = params.print_realtime = params.print_special = params.print_timestamps = false;
    params.abort_callback = disconnected;
    params.abort_callback_user_data = input;

    char ready[] = "OKAY";
    if (!transfer(output, ready, 4, true)) return 6;
    for (;;) {
        uint32_t count;
        if (!transfer(input, &count, sizeof(count), false)) return 0;
        // whisper.cpp uses signed sample offsets including FFT and 30-second tail padding.
        if (count > INT_MAX - WHISPER_SAMPLE_RATE * WHISPER_CHUNK_SIZE - WHISPER_N_FFT) return 7;
        char language[9]{};
        if (!transfer(input, language, 8, false)) return 7;
        const auto length = std::strlen(language);
        if (!length || std::strspn(language, "abcdefghijklmnopqrstuvwxyz") != length ||
            !std::all_of(language + length, language + 8, [](char c) { return c == 0; }) ||
            (std::strcmp(language, "auto") != 0 && lang_id(language) < 0)) return 7;
        params.language = language;
        std::string text;
        if (count) {
            std::unique_ptr<float[]> samples(new float[count]);
            if (!transfer(input, samples.get(), count * sizeof(float), false)) return 7;
            if (transcribe(context.get(), params, samples.get(), static_cast<int>(count))) return 8;
            const int n = segments(context.get());
            for (int i = 0; i < n; ++i) {
                const char *part = segment_text(context.get(), i);
                if (!part) return 8;
                text += part;
                text += '\n';
            }
        }
        if (text.size() > UINT32_MAX) return 8;
        auto bytes = static_cast<uint32_t>(text.size());
        if (!transfer(output, &bytes, sizeof(bytes), true) ||
            !transfer(output, text.data(), text.size(), true)) return 6;
    }
} catch (...) {
    return 9;
}
