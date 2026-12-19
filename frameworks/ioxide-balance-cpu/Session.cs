using System.Buffers.Text;

namespace IoxideBalance;

/// <summary>
/// HTTP/1.1 for /baseline11 alone, from the ioxide entry's HttpSession: it gathers what arrives and answers every
/// complete request in it (request line, headers, Content-Length and chunked bodies, keep-alive, pipelining, a request
/// split anywhere), appending the responses to <see cref="Out"/>.
/// </summary>
internal sealed class Session
{
    private byte[] _carry = new byte[2048];
    private int _carryLen;

    public byte[] Out = new byte[4096];
    public int OutLen;
    public bool WantClose;

    public void Feed(ReadOnlySpan<byte> data)
    {
        Append(ref _carry, ref _carryLen, data);
        int pos = 0;
        while (!WantClose && TryOne(_carry.AsSpan(pos, _carryLen - pos), out int consumed, out bool close))
        {
            pos += consumed;
            WantClose = close;
        }
        if (pos > 0)
        {
            int rest = _carryLen - pos;
            if (rest > 0)
            {
                Array.Copy(_carry, pos, _carry, 0, rest);
            }
            _carryLen = rest;
        }
    }

    // One request off the front of buf, answered into Out. False while it isn't all here.
    private bool TryOne(ReadOnlySpan<byte> buf, out int consumed, out bool close)
    {
        consumed = 0;
        close = false;

        int headEnd = buf.IndexOf("\r\n\r\n"u8);
        if (headEnd < 0)
        {
            return false;
        }
        ReadOnlySpan<byte> head = buf[..headEnd];
        int lineEnd = head.IndexOf("\r\n"u8);
        if (lineEnd < 0)
        {
            lineEnd = head.Length;
        }
        ReadOnlySpan<byte> requestLine = head[..lineEnd];
        ReadOnlySpan<byte> target = default;
        int space = requestLine.IndexOf((byte)' ');
        if (space >= 0)
        {
            ReadOnlySpan<byte> rest = requestLine[(space + 1)..];
            int space2 = rest.IndexOf((byte)' ');
            target = space2 >= 0 ? rest[..space2] : rest;
        }

        int contentLength = -1;
        bool chunked = false;
        ReadOnlySpan<byte> headers = head[Math.Min(lineEnd + 2, head.Length)..];
        while (headers.Length > 0)
        {
            int nl = headers.IndexOf("\r\n"u8);
            ReadOnlySpan<byte> line = nl >= 0 ? headers[..nl] : headers;
            int colon = line.IndexOf((byte)':');
            if (colon >= 0)
            {
                ReadOnlySpan<byte> name = line[..colon];
                ReadOnlySpan<byte> value = Trim(line[(colon + 1)..]);
                if (CiEq(name, "content-length"u8))
                {
                    if (Utf8Parser.TryParse(value, out int length, out _))
                    {
                        contentLength = length;
                    }
                }
                else if (CiEq(name, "transfer-encoding"u8) && CiContains(value, "chunked"u8))
                {
                    chunked = true;
                }
                else if (CiEq(name, "connection"u8) && CiEq(value, "close"u8))
                {
                    close = true;
                }
            }
            if (nl < 0)
            {
                break;
            }
            headers = headers[(nl + 2)..];
        }

        int bodyStart = headEnd + 4;
        long bodyNumber;
        int total;
        if (chunked)
        {
            if (!DecodeChunked(buf[bodyStart..], out bodyNumber, out int used))
            {
                return false;
            }
            total = bodyStart + used;
        }
        else if (contentLength > 0)
        {
            if (buf.Length < bodyStart + contentLength)
            {
                return false;
            }
            bodyNumber = ParseLoose(buf.Slice(bodyStart, contentLength));
            total = bodyStart + contentLength;
        }
        else
        {
            bodyNumber = 0;
            total = bodyStart;
        }

        int q = target.IndexOf((byte)'?');
        ReadOnlySpan<byte> path = q >= 0 ? target[..q] : target;
        if (path.SequenceEqual("/baseline11"u8))
        {
            Span<byte> number = stackalloc byte[24];
            Utf8Formatter.TryFormat(SumAB(q >= 0 ? target[(q + 1)..] : default) + bodyNumber, number, out int n);
            AppendOut("HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: "u8);
            Span<byte> length = stackalloc byte[16];
            Utf8Formatter.TryFormat(n, length, out int m);
            AppendOut(length[..m]);
            AppendOut(close ? "\r\nConnection: close\r\n\r\n"u8 : "\r\n\r\n"u8);
            AppendOut(number[..n]);
        }
        else
        {
            AppendOut("HTTP/1.1 404 Not Found\r\nContent-Type: text/plain\r\nContent-Length: 9\r\n"u8);
            if (close)
            {
                AppendOut("Connection: close\r\n"u8);
            }
            AppendOut("\r\nNot Found"u8);
        }
        consumed = total;
        return true;
    }

    // A chunked body up to its 0-chunk and the CRLF after it (no trailers); false while that isn't all here. Its first
    // 256 bytes, read as a number, are what /baseline11 adds to its sum.
    private static bool DecodeChunked(ReadOnlySpan<byte> buf, out long bodyNumber, out int used)
    {
        bodyNumber = 0;
        used = 0;
        Span<byte> body = stackalloc byte[256];
        int bodyLen = 0, pos = 0;
        while (true)
        {
            int nl = buf[pos..].IndexOf("\r\n"u8);
            if (nl < 0 || !ParseHex(buf.Slice(pos, nl), out int size))
            {
                return false;
            }
            pos += nl + 2;
            if (size == 0)
            {
                int end = buf[pos..].IndexOf("\r\n"u8);
                if (end < 0)
                {
                    return false;
                }
                used = pos + end + 2;
                bodyNumber = ParseLoose(body[..bodyLen]);
                return true;
            }
            if (buf.Length < pos + size + 2)
            {
                return false;
            }
            int take = Math.Min(size, body.Length - bodyLen);
            buf.Slice(pos, take).CopyTo(body[bodyLen..]);
            bodyLen += take;
            pos += size;
            if (!buf.Slice(pos, 2).SequenceEqual("\r\n"u8))
            {
                return false;
            }
            pos += 2;
        }
    }

    private static long SumAB(ReadOnlySpan<byte> query)
    {
        long a = 0, b = 0;
        while (query.Length > 0)
        {
            int amp = query.IndexOf((byte)'&');
            ReadOnlySpan<byte> pair = amp >= 0 ? query[..amp] : query;
            int eq = pair.IndexOf((byte)'=');
            if (eq >= 0)
            {
                ReadOnlySpan<byte> key = pair[..eq];
                if (key.SequenceEqual("a"u8))
                {
                    a = ParseLoose(pair[(eq + 1)..]);
                }
                else if (key.SequenceEqual("b"u8))
                {
                    b = ParseLoose(pair[(eq + 1)..]);
                }
            }
            if (amp < 0)
            {
                break;
            }
            query = query[(amp + 1)..];
        }
        return a + b;
    }

    private void AppendOut(ReadOnlySpan<byte> data) => Append(ref Out, ref OutLen, data);

    private static void Append(ref byte[] buffer, ref int length, ReadOnlySpan<byte> data)
    {
        if (buffer.Length < length + data.Length)
        {
            Array.Resize(ref buffer, Math.Max(length + data.Length, buffer.Length * 2));
        }
        data.CopyTo(buffer.AsSpan(length));
        length += data.Length;
    }

    private static ReadOnlySpan<byte> Trim(ReadOnlySpan<byte> text)
    {
        int start = 0, end = text.Length;
        while (start < end && (text[start] == (byte)' ' || text[start] == (byte)'\t'))
        {
            start++;
        }
        while (end > start && (text[end - 1] == (byte)' ' || text[end - 1] == (byte)'\t'))
        {
            end--;
        }
        return text[start..end];
    }

    private static bool CiEq(ReadOnlySpan<byte> a, ReadOnlySpan<byte> b)
    {
        if (a.Length != b.Length)
        {
            return false;
        }
        for (int i = 0; i < a.Length; i++)
        {
            if (Lower(a[i]) != Lower(b[i]))
            {
                return false;
            }
        }
        return true;
    }

    private static bool CiContains(ReadOnlySpan<byte> haystack, ReadOnlySpan<byte> needle)
    {
        for (int i = 0; i + needle.Length <= haystack.Length; i++)
        {
            if (CiEq(haystack.Slice(i, needle.Length), needle))
            {
                return true;
            }
        }
        return false;
    }

    private static byte Lower(byte c) => (byte)(c >= 'A' && c <= 'Z' ? c + 32 : c);

    private static long ParseLoose(ReadOnlySpan<byte> text)
    {
        int i = 0;
        while (i < text.Length && (text[i] == ' ' || text[i] == '\t' || text[i] == '\r' || text[i] == '\n'))
        {
            i++;
        }
        bool negative = i < text.Length && text[i] == '-';
        if (negative)
        {
            i++;
        }
        long n = 0;
        while (i < text.Length && text[i] >= '0' && text[i] <= '9')
        {
            n = n * 10 + (text[i] - '0');
            i++;
        }
        return negative ? -n : n;
    }

    private static bool ParseHex(ReadOnlySpan<byte> text, out int value)
    {
        value = 0;
        bool any = false;
        foreach (byte c in text)
        {
            int digit;
            if (c >= '0' && c <= '9')
            {
                digit = c - '0';
            }
            else if (c >= 'a' && c <= 'f')
            {
                digit = c - 'a' + 10;
            }
            else if (c >= 'A' && c <= 'F')
            {
                digit = c - 'A' + 10;
            }
            else if (c == ';' || c == ' ')
            {
                break;
            }
            else
            {
                return any;
            }
            value = value * 16 + digit;
            any = true;
        }
        return any;
    }
}
