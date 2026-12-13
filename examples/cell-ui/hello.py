import ctypes as C
import os

OK, AGAIN, CLOSED, NO_MEMORY, PENDING = 0, 1, 2, -5, -6
VIEWPORT, FRAME_RESULT, INPUT = 1, 2, 3
KEY_DOWN, ESCAPE = 6, 53


class Viewport(C.Structure):
    _fields_ = [
        (name, C.c_uint32)
        for name in ("generation", "columns", "rows", "max_frame_bytes")
    ]


class Input(C.Structure):
    _fields_ = [
        (name, C.c_uint32)
        for name in ("kind", "key_code", "modifiers", "column", "row", "text_bytes")
    ] + [("text", C.c_uint8 * 1024)]


class Event(C.Structure):
    _fields_ = [
        ("kind", C.c_uint32),
        ("frame_id", C.c_uint32),
        ("accepted", C.c_uint32),
        ("viewport", Viewport),
        ("input", Input),
    ]


def load_library():
    path = os.environ.get("RINZU_CELL_UI_LIBRARY")
    if not path:
        raise RuntimeError("Run this example inside a packaged Rinzu Terminal pane")
    lib = C.CDLL(path)
    lib.rzui_abi_version.restype = C.c_uint32
    if lib.rzui_abi_version() != 1:
        raise RuntimeError("Unsupported Cell UI library ABI")
    lib.rzui_status_string.argtypes = [C.c_int32]
    lib.rzui_status_string.restype = C.c_char_p
    lib.rzui_open.argtypes = [
        C.c_char_p,
        C.POINTER(C.c_char_p),
        C.c_size_t,
        C.POINTER(C.c_void_p),
    ]
    lib.rzui_next.argtypes = [C.c_void_p, C.c_int32, C.POINTER(Event)]
    lib.rzui_frame_create.argtypes = []
    lib.rzui_frame_create.restype = C.c_void_p
    lib.rzui_frame_destroy.argtypes = [C.c_void_p]
    lib.rzui_frame_destroy.restype = None
    lib.rzui_frame_begin.argtypes = [C.c_void_p, C.c_size_t, C.c_size_t]
    lib.rzui_frame_add.argtypes = [
        C.c_void_p,
        C.c_uint32,
        C.c_uint32,
        C.c_uint32,
        C.c_uint32,
        C.c_uint32,
        C.c_uint32,
        C.c_char_p,
        C.c_size_t,
    ]
    lib.rzui_frame_submit.argtypes = [
        C.c_void_p,
        C.c_uint32,
        C.c_void_p,
        C.c_void_p,
        C.POINTER(C.c_uint32),
    ]
    lib.rzui_close.argtypes = [C.c_void_p]
    lib.rzui_close.restype = None
    return lib


def check(lib, status):
    if status < 0:
        raise RuntimeError(lib.rzui_status_string(status).decode("utf-8"))


def main():
    lib = load_library()
    pane = C.c_void_p()
    check(lib, lib.rzui_open(None, None, 0, C.byref(pane)))
    builder = None
    event, frame_id = Event(), C.c_uint32()
    generation, columns, dirty = 0, 0, False
    try:
        builder = lib.rzui_frame_create()
        if builder is None:
            check(lib, NO_MEMORY)
        while True:
            status = lib.rzui_next(pane, 100, C.byref(event))
            if status == CLOSED:
                return
            check(lib, status)
            if status == OK:
                if event.kind == VIEWPORT:
                    generation, columns = (
                        event.viewport.generation,
                        event.viewport.columns,
                    )
                    dirty = True
                elif (
                    event.kind == INPUT
                    and event.input.kind == KEY_DOWN
                    and event.input.key_code == ESCAPE
                ):
                    return
                elif event.kind == FRAME_RESULT and not event.accepted and not dirty:
                    raise RuntimeError("Rinzu Terminal rejected the frame")
            if dirty:
                text = "Python こんにちは".encode("utf-8")
                width = 17
                if columns < width:
                    text = b"Python"[:columns]
                    width = len(text)
                check(lib, lib.rzui_frame_begin(builder, 1, len(text)))
                check(
                    lib,
                    lib.rzui_frame_add(
                        builder, 0, 0, width, 0xEAF3FF, 0x233B50, 1, text, len(text)
                    ),
                )
                sent = lib.rzui_frame_submit(
                    pane, generation, None, builder, C.byref(frame_id)
                )
                if sent not in (AGAIN, PENDING):
                    check(lib, sent)
                    dirty = False
    finally:
        lib.rzui_frame_destroy(builder)
        lib.rzui_close(pane)


if __name__ == "__main__":
    main()
