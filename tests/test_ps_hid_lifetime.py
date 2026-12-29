"""An outstanding native HID read owns its buffers until cancellation has completed."""
import ctypes
import gc
from types import SimpleNamespace
import unittest
import weakref

from openrecomp import ps_hid


class NativeReaderLifetime(unittest.TestCase):
    def reader(self):
        class Overlapped(ctypes.Structure):
            _fields_ = [("hEvent", ctypes.c_void_p)]

        self.events = []
        self.buffers = []

        def cancel(handle, pointer):
            self.assertTrue(all(ref() is not None for ref in self.buffers))
            self.events.append(("cancel", handle))
            return True

        def completed(handle, pointer, got, wait):
            self.assertTrue(wait)
            self.assertTrue(all(ref() is not None for ref in self.buffers))
            self.events.append(("wait", handle))
            return False  # ERROR_OPERATION_ABORTED is a completed cancellation too.

        api = SimpleNamespace(Overlapped=Overlapped, w=SimpleNamespace(DWORD=ctypes.c_uint32),
            k32=SimpleNamespace(CreateEventW=lambda *args: 29, CancelIoEx=cancel,
                                GetOverlappedResult=completed,
                                CloseHandle=lambda handle: self.events.append(("close", handle))))
        reader = ps_hid._Win32Reader(api, 17, 64)
        self.buffers = [weakref.ref(reader.buf), weakref.ref(reader.ov)]
        reader.pending = True
        return reader

    def test_collecting_reader_cancels_and_reaps_before_releasing_native_buffers(self):
        reader = self.reader()
        ref = weakref.ref(reader)
        del reader
        gc.collect()
        self.assertIsNone(ref())
        self.assertEqual(self.events, [("cancel", 17), ("wait", 17), ("close", 17), ("close", 29)])
        self.assertTrue(all(ref() is None for ref in self.buffers))

    def test_explicit_close_then_collection_never_closes_handles_twice(self):
        reader = self.reader()
        reader.close()
        reader.close()
        del reader
        gc.collect()
        self.assertEqual(self.events, [("cancel", 17), ("wait", 17), ("close", 17), ("close", 29)])


if __name__ == "__main__":
    unittest.main()
