"""Display geometry unit tests; no OS calls, downloads or external windows."""
import unittest
from unittest.mock import Mock, patch
import ctypes
from types import SimpleNamespace

from desktop_dpi import NativeWindowMetrics, native_window_metrics, resize_to_work_area


class NativeWorkAreaTests(unittest.TestCase):
    def test_windows_taskbar_and_decorations_reduce_client_capacity(self):
        # 1024x768 screen, 40px taskbar, 16px total horizontal frame and
        # 39px top/bottom nonclient area. A 720px client cannot fit.
        m = NativeWindowMetrics(
            (0, 0, 1024, 728), (2, 2, 978, 721), (10, 33, 970, 713),
            (10, 33, 970, 713), 123, 96,
        )
        self.assertEqual(m.capacity, (1000, 681))
        self.assertLess(m.capacity[1], 720)

    def test_dpi_coordinate_space_conversion(self):
        # Win32 sees two physical pixels per Tk layout unit; preserve the
        # frame budget and convert capacity back into Tk units.
        m = NativeWindowMetrics(
            (-1920, 0, 0, 1040), (-1920, 0, -600, 850),
            (-1908, 46, -612, 838), (0, 0, 648, 396), 123, 192,
        )
        self.assertEqual(m.capacity, (944, 487))

    def test_fallback_never_exceeds_small_screen(self):
        m = NativeWindowMetrics((0, 0, 640, 560), (0, 0, 640, 560),
                                  (0, 0, 640, 560), (0, 0, 640, 560))
        self.assertEqual(m.capacity, (640, 560))
        tiny = NativeWindowMetrics((0, 0, 500, 400), (0, 0, 500, 400),
                                     (0, 0, 500, 400), (0, 0, 500, 400))
        self.assertEqual(tiny.capacity, (500, 400))

    def test_native_metrics_use_monitor_work_area_and_wrapper_not_full_screen(self):
        # Exercise the Win32 binding's data flow without claiming the actual
        # Windows API was executed on this non-Windows unit-test host.
        window = Mock()
        window.winfo_rootx.return_value = 10
        window.winfo_rooty.return_value = 33
        window.winfo_width.return_value = 960
        window.winfo_height.return_value = 680
        window.winfo_screenwidth.return_value = 1024
        window.winfo_screenheight.return_value = 768
        window.winfo_id.return_value = 101
        user32 = SimpleNamespace(
            GetAncestor=Mock(return_value=202), MonitorFromWindow=Mock(return_value=303),
            GetMonitorInfoW=Mock(), GetWindowRect=Mock(), GetClientRect=Mock(),
            ClientToScreen=Mock(), GetDpiForWindow=Mock(return_value=96),
        )

        def set_rect(target, values):
            target.left, target.top, target.right, target.bottom = values

        def monitor(handle, pointer):
            self.assertEqual(handle, 303)
            info = pointer._obj
            self.assertEqual(info.cbSize, ctypes.sizeof(info))
            set_rect(info.rcMonitor, (0, 0, 1024, 768))
            set_rect(info.rcWork, (0, 0, 1024, 728))
            return 1

        def frame(handle, pointer):
            self.assertEqual(handle, 202)
            set_rect(pointer._obj, (2, 2, 978, 721))
            return 1

        def client(handle, pointer):
            self.assertEqual(handle, 101)
            set_rect(pointer._obj, (0, 0, 960, 680))
            return 1

        def origin(handle, pointer):
            self.assertEqual(handle, 101)
            pointer._obj.x, pointer._obj.y = 10, 33
            return 1

        user32.GetMonitorInfoW.side_effect = monitor
        user32.GetWindowRect.side_effect = frame
        user32.GetClientRect.side_effect = client
        user32.ClientToScreen.side_effect = origin
        with patch('desktop_dpi.os.name', 'nt'), patch.object(ctypes, 'windll', SimpleNamespace(user32=user32), create=True):
            measured = native_window_metrics(window)
        self.assertEqual(measured.work, (0, 0, 1024, 728))
        self.assertEqual(measured.frame, (2, 2, 978, 721))
        self.assertEqual(measured.client, (10, 33, 970, 713))
        self.assertEqual(measured.hwnd, 202)
        self.assertEqual(measured.dpi, 96)
        self.assertEqual(measured.capacity, (1000, 681))
        user32.GetAncestor.assert_called_once_with(101, 2)
        user32.MonitorFromWindow.assert_called_once_with(202, 2)

    def test_fit_clamps_client_and_centers_decorated_frame(self):
        before = NativeWindowMetrics(
            (0, 0, 1024, 728), (2, 2, 978, 721), (10, 33, 970, 713),
            (10, 33, 970, 713), 123, 96,
        )
        after = NativeWindowMetrics(
            before.work, (2, 2, 1018, 722), (10, 33, 1010, 714),
            (10, 33, 1010, 714), 123, 96,
        )
        window = Mock()
        window.minsize.return_value = (960, 680)
        with patch('desktop_dpi.native_window_metrics', side_effect=[before, after]), \
             patch('desktop_dpi._move_windows_frame', return_value=True) as move:
            self.assertEqual(resize_to_work_area(window, 1020, 720), (1000, 681))
        window.geometry.assert_called_once_with('1000x681')
        window.minsize.assert_called_with(960, 680)
        move.assert_called_once_with(123, 4, 4)

    def test_fit_negative_origin_and_smaller_work_area_minimum(self):
        before = NativeWindowMetrics(
            (-1024, -760, 0, -80), (-1024, -760, -48, -41),
            (-1016, -729, -56, -49), (-1016, -729, -56, -49), 456, 96,
        )
        after = NativeWindowMetrics(
            before.work, (-1024, -760, -8, -88),
            (-1016, -729, -16, -96), (-1016, -729, -16, -96), 456, 96,
        )
        window = Mock()
        with patch('desktop_dpi.native_window_metrics', side_effect=[before, after]), \
             patch('desktop_dpi._move_windows_frame', return_value=True) as move:
            self.assertEqual(resize_to_work_area(window, 1320, 880, reset_minimum=True), (1000, 633))
        window.minsize.assert_called_with(960, 633)
        move.assert_called_once_with(456, -1020, -756)


if __name__ == '__main__':
    unittest.main()
