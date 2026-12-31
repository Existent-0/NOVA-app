/* NOVA's head tracking bridge for Linux.
 *
 * Star Citizen runs under Wine, and the TrackIR library it loads (opentrack's
 * NPClient64.dll) reads the head pose from Windows shared memory named FT_SharedMem.
 * That memory lives inside Wine, where NOVA, a Linux program, can't create it. So NOVA
 * writes the same 108 bytes to a file in /dev/shm and starts this small program inside
 * the game's Wine prefix to copy them across, about 250 times a second. opentrack's own
 * Wine output works the same way.
 *
 *   nova-headtrack-bridge.exe <the file, as Wine sees it, e.g. Z:\dev\shm\nova-headtrack>
 *
 * It copies the pose and the key from the file to the shared memory, and the game's ID
 * (which the DLL writes when the game registers) back to the file, so NOVA can tell the
 * game is reading. It ends, centering the view, when NOVA stops writing for 2 seconds.
 * The game never loads this program.
 */
#include <stdio.h>
#include <string.h>
#include <windows.h>

#define SIZE 108
#define ANGLES_AT 12
#define GAME_AT 92
#define KEY_AT 96

int main(int argc, char **argv)
{
    HANDLE file, file_map, shared;
    volatile unsigned char *src, *dst;
    unsigned last_id = 0;
    DWORD last_change;
    int seen = 0;

    if (argc < 2) {
        printf("usage: nova-headtrack-bridge.exe <pose file>\n");
        return 2;
    }
    file = CreateFileA(argv[1], GENERIC_READ | GENERIC_WRITE,
                       FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    if (file == INVALID_HANDLE_VALUE) {
        printf("can't open %s (error %lu)\n", argv[1], GetLastError());
        return 3;
    }
    file_map = CreateFileMappingA(file, NULL, PAGE_READWRITE, 0, SIZE, NULL);
    src = file_map ? MapViewOfFile(file_map, FILE_MAP_ALL_ACCESS, 0, 0, SIZE) : NULL;
    shared = CreateFileMappingA(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, SIZE,
                                "FT_SharedMem");
    dst = shared ? MapViewOfFile(shared, FILE_MAP_ALL_ACCESS, 0, 0, SIZE) : NULL;
    if (!src || !dst) {
        printf("can't map the memory (error %lu)\n", GetLastError());
        return 4;
    }
    printf("bridging\n");
    fflush(stdout);

    timeBeginPeriod(1);
    last_change = GetTickCount();
    for (;;) {
        unsigned id;
        memcpy(&id, (void *)src, sizeof id);
        if (id != last_id) {
            last_id = id;
            last_change = GetTickCount();
            seen = 1;
        } else if (GetTickCount() - last_change > (seen ? 2000u : 15000u)) {
            break; /* NOVA stopped writing, or never started */
        }
        memcpy((void *)(dst + KEY_AT), (void *)(src + KEY_AT), SIZE - KEY_AT);
        memcpy((void *)dst, (void *)src, GAME_AT);
        memcpy((void *)(src + GAME_AT), (void *)(dst + GAME_AT), 4);
        Sleep(4);
    }
    timeEndPeriod(1);
    memset((void *)(dst + ANGLES_AT), 0, 24); /* angles and position exactly zero: not tracking */
    return 0;
}
