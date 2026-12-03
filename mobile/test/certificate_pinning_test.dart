import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/api/certificate_pinning.dart';

const _leafPem = '''
-----BEGIN CERTIFICATE-----
MIIDmDCCAx6gAwIBAgISBuZgfTonfGhZv7zkNA6mKHrqMAoGCCqGSM49BAMDMDMx
CzAJBgNVBAYTAlVTMRYwFAYDVQQKEw1MZXQncyBFbmNyeXB0MQwwCgYDVQQDEwNZ
RTIwHhcNMjYxMDA4MTQxNTEzWhcNMjcwMTA2MTQxNTEyWjAfMR0wGwYDVQQDExRk
YXRhLmttcy1jb25uZWN0LmNvbTBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABKf0
k93ZLVPtBXSpUrmGz1VqsWzRZD+Pgsh59H40Qzkv47wo/go4PJrRneG0d9yOPKHg
Q5UpZnRuPwzJ6DyTMC+jggIkMIICIDAOBgNVHQ8BAf8EBAMCB4AwEwYDVR0lBAww
CgYIKwYBBQUHAwEwDAYDVR0TAQH/BAIwADAdBgNVHQ4EFgQURIQpLGm+XlPPvyYG
Jjfksmc2oEAwHwYDVR0jBBgwFoAUuVnyjs8i8IbTN0j/dhQYuoLYVYcwMwYIKwYB
BQUHAQEEJzAlMCMGCCsGAQUFBzAChhdodHRwOi8veWUyLmkubGVuY3Iub3JnLzAf
BgNVHREEGDAWghRkYXRhLmttcy1jb25uZWN0LmNvbTATBgNVHSAEDDAKMAgGBmeB
DAECATAvBgNVHR8EKDAmMCSgIqAghh5odHRwOi8veWUyLmMubGVuY3Iub3JnLzEw
Ny5jcmwwggENBgorBgEEAdZ5AgQCBIH+BIH7APkAdwBgTJqven93XwHUBvySDciZ
6wscffjJUhv6+hd3O5eLyQAAAaEcE9O2AAAEAwBIMEYCIQDowPZW+iDfUcD9TmNF
6PXmWK1KouseYdTu6axum0YzIgIhAM0IZBAB9PDRXLAX1BZu9C+Y7EZzCQr0FXqS
IA1OHpmcAH4AjspHC6zeavOiBrCkeoS3Rv4fxr+VPiXmm07kAkjzxugAAAGhHBPT
tgAIAAAFAB8yCyoEAwBHMEUCICf39RIMi3/oR8IDCDQgpiYPi01evMkmfuQrdoLM
N6BeAiEA3jefJIiPYH+AYStTXLEMGZ7NP5BVBfScIfHdXkiCiCUwCgYIKoZIzj0E
AwMDaAAwZQIwOLNDeBq7jopBjKP8teHkEQOMrXrmF/3cJr2GTcZpCjGqDEx+H8oY
NMcEuRQALLEaAjEA0mZfdnRwfsvDbXmpLNm0vNS25gH7WFJUBEzpAzpDO16Mww8u
i4Bp9+CMDiJqXA0W
-----END CERTIFICATE-----
''';

Uint8List _derFromPem(String pem) {
  final b64 = pem
      .replaceAll(RegExp(r'-----[^-]+-----'), '')
      .replaceAll(RegExp(r'\s'), '');
  return Uint8List.fromList(base64Decode(b64));
}

void main() {
  test('extracts the live leaf SPKI pin', () {
    expect(
      spkiSha256Base64(_derFromPem(_leafPem)),
      '+F2LFyhzIh+xFr1thvFK9dwWAcbT3/uCys8io+ZFlK0=',
    );
    expect(
      kLeafSpkiPins.contains('+F2LFyhzIh+xFr1thvFK9dwWAcbT3/uCys8io+ZFlK0='),
      isTrue,
    );
  });

  test('pins only the production HTTPS API host outside debug', () {
    expect(
      shouldPinCertificates(
        host: 'data.kms-connect.com',
        apiBaseUrl: 'https://data.kms-connect.com',
        debugMode: false,
      ),
      isTrue,
    );
    expect(
      shouldPinCertificates(
        host: 'data.kms-connect.com',
        apiBaseUrl: 'https://data.kms-connect.com',
        debugMode: true,
      ),
      isFalse,
    );
    expect(
      shouldPinCertificates(
        host: 'data.kms-connect.com',
        apiBaseUrl: 'http://192.168.0.10:8000',
        debugMode: false,
      ),
      isFalse,
    );
    expect(
      shouldPinCertificates(
        host: 'evil.example',
        apiBaseUrl: 'https://data.kms-connect.com',
        debugMode: false,
      ),
      isFalse,
    );
  });

  test('accepts known Let\'s Encrypt intermediates as a rotation safety net', () {
    expect(
      isKnownLetsEncryptIssuer("C=US, O=Let's Encrypt, CN=YE2"),
      isTrue,
    );
    expect(
      isKnownLetsEncryptIssuer('/C=US/O=Let\'s Encrypt/CN=E7'),
      isTrue,
    );
    expect(
      isKnownLetsEncryptIssuer('O=Corporate Proxy CA, CN=MITM'),
      isFalse,
    );
  });
}
