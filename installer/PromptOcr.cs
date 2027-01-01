using System;
using System.IO;
using System.Text;
using Windows.Globalization;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

// One-shot panel/compass reads and a reusable English OCR session for title crops.
internal static class PromptOcr
{
    private static T Result<T>(Windows.Foundation.IAsyncOperation<T> operation)
    {
        while (operation.Status == Windows.Foundation.AsyncStatus.Started)
            System.Threading.Thread.Sleep(2);
        return operation.GetResults();
    }

    private static bool ReadLines(OcrEngine engine, byte[] data, TextWriter output)
    {
        using (var stream = new InMemoryRandomAccessStream())
        {
            using (var writer = new DataWriter(stream))
            {
                writer.WriteBytes(data);
                Result(writer.StoreAsync());
                writer.DetachStream();
            }
            stream.Seek(0);
            var decoder = Result(BitmapDecoder.CreateAsync(stream));
            using (var bitmap = Result(decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8,
                        BitmapAlphaMode.Ignore)))
            {
                var result = Result(engine.RecognizeAsync(bitmap));
                foreach (var line in result.Lines)
                {
                    var box = line.Words[0].BoundingRect;
                    output.WriteLine("{0}\t{1}\t{2}", (int)box.X, (int)box.Y, line.Text);
                }
                return result.Lines.Count > 0;
            }
        }
    }

    // Length-prefixed BMP requests and UTF-8 TSV replies. A complete empty
    // reply means the engine found no text; EOF is never an empty match.
    private static void ReadTitles(OcrEngine engine, Stream input)
    {
        using (var reader = new BinaryReader(input))
        using (var writer = new BinaryWriter(Console.OpenStandardOutput()))
        {
            while (true)
            {
                byte[] header = reader.ReadBytes(4);
                if (header.Length == 0) return;
                if (header.Length != 4) throw new EndOfStreamException();
                int size = BitConverter.ToInt32(header, 0);
                if (size <= 0 || size > 8 * 1024 * 1024)
                    throw new InvalidDataException("Invalid title image size");
                byte[] data = reader.ReadBytes(size);
                if (data.Length != size) throw new EndOfStreamException();
                using (var text = new StringWriter())
                {
                    ReadLines(engine, data, text);
                    byte[] reply = Encoding.UTF8.GetBytes(text.ToString());
                    writer.Write(reply.Length);
                    writer.Write(reply);
                    writer.Flush();
                }
            }
        }
    }

    private static int Main(string[] args)
    {
        try
        {
            var engine = OcrEngine.TryCreateFromLanguage(new Language("en-US"));
            if (engine == null) throw new InvalidOperationException("English Windows OCR is unavailable");
            Console.OutputEncoding = new UTF8Encoding(false);
            using (var input = Console.OpenStandardInput())
            using (var buffer = new MemoryStream())
            {
                if (args.Length == 1 && args[0] == "--title-stream")
                {
                    ReadTitles(engine, input);
                    return 0;
                }
                input.CopyTo(buffer);
                buffer.Position = 0;
                if (args.Length == 1 && args[0] == "--panel-and-compass")
                {
                    using (var reader = new BinaryReader(buffer))
                    {
                        int panelSize = reader.ReadInt32();
                        if (panelSize <= 0 || panelSize >= buffer.Length - buffer.Position)
                            throw new InvalidDataException("Invalid panel size");
                        if (!ReadLines(engine, reader.ReadBytes(panelSize), Console.Out))
                        {
                            Console.WriteLine("compass");
                            ReadLines(engine, reader.ReadBytes(checked((int)(buffer.Length - buffer.Position))), Console.Out);
                        }
                    }
                }
                else if (args.Length == 0)
                    ReadLines(engine, buffer.ToArray(), Console.Out);
                else
                    throw new ArgumentException("Unexpected OCR arguments");
            }
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.GetBaseException().Message);
            return 1;
        }
    }
}
