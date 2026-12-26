using System.Numerics;

namespace Application.Core;

/// <summary>Calculates with amounts written as text, without rounding and without a limit of digits.</summary>
public static class Amounts
{
    private static (BigInteger Digits, int Places) Parts(string text)
    {
        var p = text.Split('.');
        return (BigInteger.Parse(string.Concat(p)), p.Length > 1 ? p[1].Length : 0);
    }

    private static string Write(BigInteger digits, int places)
    {
        var text = BigInteger.Abs(digits).ToString().PadLeft(places + 1, '0');
        if (places > 0) text = (text[..^places] + "." + text[^places..]).TrimEnd('0').TrimEnd('.');
        return digits.Sign < 0 ? "-" + text : text;
    }

    public static string Calculate(string op, string left, string right)
    {
        var ((a, pa), (b, pb)) = (Parts(left), Parts(right));
        if (op == "multiply") return Write(a * b, pa + pb);
        var places = Math.Max(pa, pb);
        a *= BigInteger.Pow(10, places - pa);
        b *= BigInteger.Pow(10, places - pb);
        return Write(op == "add" ? a + b : a - b, places);
    }

    /// <summary>Half away from zero, as people round.</summary>
    public static string Rounded(string text, int scale)
    {
        var (digits, places) = Parts(text);
        if (places <= scale) return text;
        var cut = BigInteger.Pow(10, places - scale);
        var whole = BigInteger.DivRem(BigInteger.Abs(digits), cut, out var rest);
        if (rest * 2 >= cut) whole += 1;
        return Write(digits.Sign < 0 ? -whole : whole, scale);
    }

    public static int Compare(string left, string right) => Calculate("subtract", left, right) is var d && d == "0" ? 0 : d[0] == '-' ? -1 : 1;
}
