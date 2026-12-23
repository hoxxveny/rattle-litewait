package com.example;

import java.math.BigInteger;
import java.util.Locale;

public final class Text {
    public static String shout(String text) {
        return text.toUpperCase(Locale.ROOT) + "!";
    }

    public static String factorial(String number) {
        BigInteger product = BigInteger.ONE;
        for (int i = 2; i <= Integer.parseInt(number); i++) product = product.multiply(BigInteger.valueOf(i));
        return product.toString();
    }
}
