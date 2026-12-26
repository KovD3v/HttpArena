package httparena;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Base64;
import org.eclipse.jetty.util.ssl.SslContextFactory;

/** Loads the mounted PEM pair into the key store JSSE reads. */
final class Certificate {
  private static final Path CERTIFICATE = Path.of("/certs/server.crt");
  private static final Path KEY = Path.of("/certs/server.key");
  // The key store never leaves memory; JSSE only asks that both passwords match.
  private static final String PASSWORD = "in-memory";

  private Certificate() {}

  static boolean isMounted() {
    return Files.exists(CERTIFICATE) && Files.exists(KEY);
  }

  static void configure(SslContextFactory.Server tls) {
    try {
      tls.setKeyStore(keyStore());
      tls.setKeyStorePassword(PASSWORD);
    } catch (IOException | GeneralSecurityException failure) {
      throw new IllegalStateException("Cannot load the certificate from /certs", failure);
    }
  }

  private static KeyStore keyStore() throws IOException, GeneralSecurityException {
    var pem = Files.readString(KEY).replaceAll("-----[A-Z ]+-----|\\s", "");
    var key = KeyFactory.getInstance("RSA")
        .generatePrivate(new PKCS8EncodedKeySpec(Base64.getDecoder().decode(pem)));

    try (var input = Files.newInputStream(CERTIFICATE)) {
      var chain = CertificateFactory.getInstance("X.509")
          .generateCertificates(input)
          .toArray(java.security.cert.Certificate[]::new);

      var keyStore = KeyStore.getInstance("PKCS12");
      keyStore.load(null, null);
      keyStore.setKeyEntry("server", key, PASSWORD.toCharArray(), chain);
      return keyStore;
    }
  }
}
