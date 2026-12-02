#!/bin/sh
# Create "PAROLA Dev", a self-signed code-signing identity in the login keychain (decision 0062).
#
# Why: macOS ties the privacy permissions (Microphone, Accessibility, Input Monitoring) to the
# app's signature. An ad-hoc signature changes with every build, so every rebuild would lose
# them. With a certificate of its own the app keeps the same identity across rebuilds, and
# app/build.sh uses it when it is there. Local only: it is trusted by nobody else and is not a
# Developer ID (no notarization, no distribution).
#
# Run once per Mac. Safe to run again: it does nothing if the identity already exists.
set -eu
name="PAROLA Dev"
keychain="$HOME/Library/Keychains/login.keychain-db"

if security find-certificate -c "$name" "$keychain" >/dev/null 2>&1; then
    echo "\"$name\" is already in the login keychain"
    exit 0
fi

# The system LibreSSL writes a PKCS#12 file the keychain can import (OpenSSL 3+ needs -legacy).
ssl=/usr/bin/openssl
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/cert.cnf" <<CNF
[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN = $name
[ext]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
CNF
"$ssl" req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$tmp/cert.cnf" \
    -keyout "$tmp/key.pem" -out "$tmp/cert.pem" 2>/dev/null
# A throwaway password: the file exists only until the import below.
pass=$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24)
"$ssl" pkcs12 -export -inkey "$tmp/key.pem" -in "$tmp/cert.pem" -name "$name" \
    -out "$tmp/id.p12" -passout "pass:$pass"
# -T: codesign may use the key without asking each time.
security import "$tmp/id.p12" -k "$keychain" -P "$pass" -T /usr/bin/codesign >/dev/null
echo "created \"$name\" in the login keychain; app/build.sh will sign with it"
