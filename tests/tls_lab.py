import datetime
import ipaddress
import ssl

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def certificates(root):
    now = datetime.datetime.now(datetime.timezone.utc)

    def issue(label, ca=None, client=False, expired=False, wrong=False):
        private = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
        builder = (x509.CertificateBuilder()
                   .subject_name(name).issuer_name(ca[1].subject if ca else name)
                   .public_key(private.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - datetime.timedelta(days=2))
                   .not_valid_after(now + datetime.timedelta(days=-1 if expired else 1))
                   .add_extension(x509.BasicConstraints(ca=ca is None, path_length=None), True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(private.public_key()), False)
                   .add_extension(x509.KeyUsage(True, False, False, False, False,
                                                ca is None, ca is None, False, False), True))
        if ca:
            usage = ExtendedKeyUsageOID.CLIENT_AUTH if client else ExtendedKeyUsageOID.SERVER_AUTH
            san = x509.IPAddress(ipaddress.ip_address("127.0.0.2" if wrong else "127.0.0.1"))
            builder = (builder.add_extension(x509.ExtendedKeyUsage([usage]), False)
                       .add_extension(x509.SubjectAlternativeName([san]), False)
                       .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
                           ca[0].public_key()), False))
        cert = builder.sign(ca[0] if ca else private, hashes.SHA256())
        (root / f"{label}.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        path = root / f"{label}.key"
        path.touch(mode=0o600)
        path.write_bytes(private.private_bytes(serialization.Encoding.PEM,
                                              serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
        return private, cert

    ca = issue("ca")
    issue("server", ca)
    issue("renewed", ca)
    issue("client", ca, client=True)
    issue("wrong", ca, wrong=True)
    issue("expired", ca, expired=True)
    issue("other")


def server_context(root, label="server", version=None):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(root / f"{label}.pem", root / f"{label}.key")
    if version:
        ctx.minimum_version = ctx.maximum_version = version
    return ctx
