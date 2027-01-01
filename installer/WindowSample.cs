using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Threading;
using Windows.Foundation;
using Windows.Graphics.Capture;
using Windows.Graphics.DirectX;
using Windows.Graphics.DirectX.Direct3D11;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;

// One OS-managed frame from a single HWND. Pixel data goes only to the parent pipe.
internal static class WindowSample
{
    [ComImport, Guid("3628E81B-3CAC-4C60-B7F4-23CE0E0C3356"),
     InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IGraphicsCaptureItemInterop
    {
        [PreserveSig] int CreateForWindow(IntPtr hwnd, ref Guid iid, out IntPtr item);
        [PreserveSig] int CreateForMonitor(IntPtr monitor, ref Guid iid, out IntPtr item);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    private struct Point { public int X, Y; }

    [DllImport("user32.dll")] private static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] private static extern IntPtr GetThreadDpiAwarenessContext();
    [DllImport("user32.dll")] private static extern int GetAwarenessFromDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr hwnd, out Rect rect);
    [DllImport("user32.dll")] private static extern bool ClientToScreen(IntPtr hwnd, ref Point origin);
    [DllImport("dwmapi.dll")] private static extern int DwmGetWindowAttribute(IntPtr hwnd, uint attr, out Rect rect, uint bytes);
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("d3d11.dll")] private static extern int D3D11CreateDevice(IntPtr adapter, int driver,
        IntPtr software, uint flags, IntPtr levels, uint count, uint sdk, out IntPtr device,
        out int level, out IntPtr context);
    [DllImport("d3d11.dll")] private static extern int CreateDirect3D11DeviceFromDXGIDevice(
        IntPtr dxgi, out IntPtr device);

    private static IDirect3DDevice Device()
    {
        IntPtr device = IntPtr.Zero, context = IntPtr.Zero, dxgi = IntPtr.Zero, winrt = IntPtr.Zero;
        try
        {
            int level;
            Marshal.ThrowExceptionForHR(D3D11CreateDevice(IntPtr.Zero, 1, IntPtr.Zero, 0x20,
                IntPtr.Zero, 0, 7, out device, out level, out context));
            Guid iid = new Guid("54EC77FA-1377-44E6-8C32-88FD5F44C84C");
            Marshal.ThrowExceptionForHR(Marshal.QueryInterface(device, ref iid, out dxgi));
            Marshal.ThrowExceptionForHR(CreateDirect3D11DeviceFromDXGIDevice(dxgi, out winrt));
            return (IDirect3DDevice)Marshal.GetObjectForIUnknown(winrt);
        }
        finally
        {
            foreach (IntPtr p in new[] { winrt, dxgi, context, device })
                if (p != IntPtr.Zero) Marshal.Release(p);
        }
    }

    private static GraphicsCaptureItem Item(IntPtr hwnd)
    {
        var factory = (IGraphicsCaptureItemInterop)WindowsRuntimeMarshal.GetActivationFactory(typeof(GraphicsCaptureItem));
        Guid iid = new Guid("79C3F95B-31F7-4EC2-A464-632EF5D30760");
        IntPtr item;
        Marshal.ThrowExceptionForHR(factory.CreateForWindow(hwnd, ref iid, out item));
        try { return (GraphicsCaptureItem)Marshal.GetObjectForIUnknown(item); }
        finally { Marshal.Release(item); }
    }

    private static void CheckWindow(IntPtr hwnd, uint pid)
    {
        uint owner;
        if (GetForegroundWindow() != hwnd || GetWindowThreadProcessId(hwnd, out owner) == 0 || owner != pid)
            throw new InvalidOperationException("Game focus or window ownership changed");
    }

    private static void Wait(IAsyncInfo operation)
    {
        var timer = Stopwatch.StartNew();
        while (operation.Status == AsyncStatus.Started)
        {
            if (timer.ElapsedMilliseconds > 2000)
                throw new TimeoutException("Windows frame transfer timed out");
            Thread.Sleep(4);
        }
    }

    private static T Result<T>(IAsyncOperation<T> op)
    {
        Wait(op);
        return op.GetResults();
    }

    private static BitmapBounds ClientBounds(IntPtr hwnd, int width, int height)
    {
        Rect client, outer;
        if (!GetClientRect(hwnd, out client) || client.Right <= 0 || client.Bottom <= 0)
            throw new InvalidOperationException("Game client area unavailable");
        int x = 0, y = 0;
        if (client.Right != width || client.Bottom != height)
        {
            Point origin = new Point();
            if (!ClientToScreen(hwnd, ref origin) || DwmGetWindowAttribute(hwnd, 9, out outer, 16) != 0
                || outer.Right - outer.Left != width || outer.Bottom - outer.Top != height)
                throw new InvalidOperationException("Cannot align captured surface with game client area");
            x = origin.X - outer.Left;
            y = origin.Y - outer.Top;
        }
        if (x < 0 || y < 0 || x + client.Right > width || y + client.Bottom > height)
            throw new InvalidOperationException("Game client area outside capture surface");
        return new BitmapBounds { X = (uint)x, Y = (uint)y, Width = (uint)client.Right, Height = (uint)client.Bottom };
    }

    private static BitmapBounds PromptBounds(BitmapBounds client)
    {
        if (client.Width != 3840 || client.Height != 2160)
            throw new InvalidOperationException("Unsupported OCR client dimensions");
        // Client-space compass and notification region used by prompt_ocr.py.
        client.X += 1430;
        client.Y += 20;
        client.Width = 980;
        client.Height = 525;
        return client;
    }

    // Scale the reference band with HUD height; its horizontal anchor is
    // the client midpoint even on ultrawide and windowed clients.
    private static BitmapBounds MissionBounds(BitmapBounds client)
    {
        long center = client.Width * 1080L;
        long halfBand = client.Height * 672L;
        if (client.Height == 0 || center < halfBand)
            throw new InvalidOperationException("Unsupported mission OCR client dimensions");
        uint left = (uint)((center - halfBand) / 2160);
        uint right = (uint)((center + halfBand + 2159) / 2160);
        uint top = (uint)(client.Height * 20L / 2160);
        uint bottom = (uint)((client.Height * 545L + 2159) / 2160);
        return new BitmapBounds { X = checked(client.X + left), Y = checked(client.Y + top),
                                  Width = right - left, Height = bottom - top };
    }

    private static void WriteMissionTiming(long captureStart, BitmapBounds client)
    {
        Console.Error.WriteLine("capture_qpc {0} {1} {2} {3}", captureStart, Stopwatch.Frequency,
                                client.Width, client.Height);
    }

    private static void WriteBitmap(SoftwareBitmap bitmap, BitmapBounds bounds, Stream destination)
    {
        using (var memory = new InMemoryRandomAccessStream())
        {
            var encoder = Result(BitmapEncoder.CreateAsync(BitmapEncoder.BmpEncoderId, memory));
            encoder.SetSoftwareBitmap(bitmap);
            encoder.BitmapTransform.Bounds = bounds;
            var flush = encoder.FlushAsync();
            Wait(flush);
            flush.GetResults();
            using (var reader = new DataReader(memory.GetInputStreamAt(0)))
            {
                var size = checked((uint)memory.Size);
                var load = reader.LoadAsync(size);
                Wait(load);
                if (load.GetResults() != size) throw new IOException("Incomplete Windows bitmap");
                var data = new byte[size];
                reader.ReadBytes(data);
                destination.Write(data, 0, data.Length);
            }
        }
    }

    private static void Capture(IDirect3DDevice device, IntPtr hwnd, uint pid, string mode)
    {
        CheckWindow(hwnd, pid);
        var item = Item(hwnd);
        var size = item.Size;
        if (size.Width <= 0 || size.Height <= 0 || (long)size.Width * size.Height > 64000000)
            throw new InvalidOperationException("Unsupported game window dimensions");
        var bounds = ClientBounds(hwnd, size.Width, size.Height);
        var crop = bounds;
        if (mode == "--mission-prompt") crop = MissionBounds(bounds);
        else if (mode == "--prompt") crop = PromptBounds(bounds);
        using (var pool = Direct3D11CaptureFramePool.CreateFreeThreaded(device,
            DirectXPixelFormat.B8G8R8A8UIntNormalized, 1, size))
        using (var session = pool.CreateCaptureSession(item))
        {
            CheckWindow(hwnd, pid);
            if (Windows.Foundation.Metadata.ApiInformation.IsPropertyPresent(
                    "Windows.Graphics.Capture.GraphicsCaptureSession", "IsCursorCaptureEnabled"))
                session.IsCursorCaptureEnabled = false;
            // Conservative lower bound on acquisition in the Windows QPC clock.
            long captureStart = Stopwatch.GetTimestamp();
            session.StartCapture();
            var timer = Stopwatch.StartNew();
            while (timer.ElapsedMilliseconds < 2000)
            {
                CheckWindow(hwnd, pid);
                using (var frame = pool.TryGetNextFrame())
                {
                    if (frame != null)
                    {
                        if (frame.ContentSize.Width != size.Width || frame.ContentSize.Height != size.Height)
                            throw new InvalidOperationException("Game window resized during capture");
                        using (var bitmap = Result(SoftwareBitmap.CreateCopyFromSurfaceAsync(frame.Surface)))
                        {
                            CheckWindow(hwnd, pid);
                            if (bitmap.PixelWidth != size.Width || bitmap.PixelHeight != size.Height)
                                throw new InvalidOperationException("Game surface dimensions changed");
                            if (!ClientBounds(hwnd, size.Width, size.Height).Equals(bounds))
                                throw new InvalidOperationException("Game client geometry changed during capture");
                            WriteBitmap(bitmap, crop, Console.OpenStandardOutput());
                            if (mode == "--mission-prompt")
                                WriteMissionTiming(captureStart, bounds);
                            else if (mode == "--prompt")
                                Console.Error.WriteLine("capture_qpc {0} {1}", captureStart, Stopwatch.Frequency);
                            return;
                        }
                    }
                }
                Thread.Sleep(12);
            }
            throw new TimeoutException("Windows supplied no game window frame");
        }
    }

    [MTAThread]
    private static int Main(string[] args)
    {
        try
        {
            // Generated pixels only. This mode does not acquire a device or HWND.
            if (args.Length == 3 && args[0] == "--self-test-mission-prompt")
            {
                int width = int.Parse(args[1]), height = int.Parse(args[2]);
                if (width <= 0 || height <= 0 || (long)width * height > 64000000)
                    throw new ArgumentException("Invalid synthetic client dimensions");
                var client = new BitmapBounds { X = 7, Y = 11, Width = (uint)width, Height = (uint)height };
                var crop = MissionBounds(client);
                var start = Stopwatch.GetTimestamp();
                // Simulate a window border and place a red pixel at a known
                // client position, independent of the computed crop.
                int surfaceWidth = checked(width + (int)client.X);
                int surfaceHeight = checked(height + (int)client.Y);
                using (var bitmap = new SoftwareBitmap(BitmapPixelFormat.Bgra8, surfaceWidth, surfaceHeight, BitmapAlphaMode.Ignore))
                using (var writer = new DataWriter())
                {
                    byte[] pixels = new byte[checked(surfaceWidth * surfaceHeight * 4)];
                    int marker = ((int)client.Y + height / 8) * surfaceWidth + (int)client.X + width / 2;
                    pixels[marker * 4 + 2] = 255;
                    writer.WriteBytes(pixels);
                    bitmap.CopyFromBuffer(writer.DetachBuffer());
                    WriteBitmap(bitmap, crop, Console.OpenStandardOutput());
                }
                WriteMissionTiming(start, client);
                return 0;
            }
            if (!SetProcessDpiAwarenessContext(new IntPtr(-4)) &&
                GetAwarenessFromDpiAwarenessContext(GetThreadDpiAwarenessContext()) != 2)
                throw new InvalidOperationException("Physical window coordinates unavailable");
            if (!GraphicsCaptureSession.IsSupported())
                throw new NotSupportedException("Windows Graphics Capture is unavailable");
            using (var device = Device())
            {
                if (args.Length == 1 && args[0] == "--self-test")
                {
                    // Exercise activation, device creation and transfer without selecting a window.
                    var factory = (IGraphicsCaptureItemInterop)WindowsRuntimeMarshal.GetActivationFactory(typeof(GraphicsCaptureItem));
                    GC.KeepAlive(factory);
                    using (var pool = Direct3D11CaptureFramePool.CreateFreeThreaded(device,
                        DirectXPixelFormat.B8G8R8A8UIntNormalized, 1, new Windows.Graphics.SizeInt32 { Width = 4, Height = 3 }))
                    using (var bitmap = new SoftwareBitmap(BitmapPixelFormat.Bgra8, 4, 3, BitmapAlphaMode.Premultiplied))
                    using (var writer = new DataWriter())
                    {
                        byte[] bgra = new byte[4 * 3 * 4];
                        for (int i = 3; i < bgra.Length; i += 4) bgra[i] = 255;
                        bgra[(4 + 2) * 4 + 2] = 255; // red at (2, 1) before cropping
                        writer.WriteBytes(bgra);
                        bitmap.CopyFromBuffer(writer.DetachBuffer());
                        WriteBitmap(bitmap, new BitmapBounds { X = 1, Width = 2, Height = 3 }, Console.OpenStandardOutput());
                    }
                }
                else if (args.Length == 1 && (args[0] == "--self-test-client" || args[0] == "--self-test-prompt"))
                {
                    long captureStart = Stopwatch.GetTimestamp();
                    var client = new BitmapBounds { Width = 3840, Height = 2160 };
                    using (var bitmap = new SoftwareBitmap(BitmapPixelFormat.Bgra8, 3840, 2160, BitmapAlphaMode.Ignore))
                        WriteBitmap(bitmap, args[0] == "--self-test-prompt" ? PromptBounds(client) : client,
                                    Console.OpenStandardOutput());
                    if (args[0] == "--self-test-prompt")
                        Console.Error.WriteLine("capture_qpc {0} {1}", captureStart, Stopwatch.Frequency);
                }
                else if (args.Length == 2 || (args.Length == 3 && (args[2] == "--prompt" || args[2] == "--mission-prompt")))
                    Capture(device, new IntPtr(long.Parse(args[0])), uint.Parse(args[1]), args.Length == 3 ? args[2] : null);
                else
                    throw new ArgumentException("Expected game HWND and PID");
            }
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("Windows Graphics Capture: {0} (0x{1:X8})", ex.Message, ex.HResult);
            return 1;
        }
    }
}
