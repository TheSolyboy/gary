#!/bin/bash
# made-up Vault items through the demo daemon's API (test card number, fake passwords)
T=$(cat /tmp/gary-demo/home/.gary/serve.token); U=http://127.0.0.1:7527
c() { curl -s -H "Authorization: Bearer $T" -H "content-type: application/json" "$@"; echo; }
c -X POST $U/v1/vault/setup -d '{"passphrase":"demo passphrase for the readme","unlock":"passphrase"}'
c -X POST $U/v1/vault/unlock -d '{"passphrase":"demo passphrase for the readme"}'
c -X POST $U/v1/vault/items -d '{"type":"login","name":"github.com","origin":"https://github.com","username":"alex-demo","password":"not-a-real-password-1"}'
c -X POST $U/v1/vault/items -d '{"type":"login","name":"Grafana","origin":"https://grafana.example.net","username":"alex","password":"not-a-real-password-2","totp":"JBSWY3DPEHPK3PXP"}'
c -X POST $U/v1/vault/items -d '{"type":"login","name":"Comboios de Portugal","origin":"https://www.cp.pt","username":"alex@example.com","password":"not-a-real-password-3"}'
c -X POST $U/v1/vault/items -d '{"type":"card","name":"Travel card","number":"4242424242424242","expiry":"08/29","cardholder":"Alex Demo"}'
c -X POST $U/v1/vault/items -d '{"type":"secret","name":"CLOUDFLARE_API_TOKEN","value":"demo-token-123","terminal":"ask"}'
c -X POST $U/v1/vault/items -d '{"type":"secret","name":"HOME_ASSISTANT_TOKEN","value":"demo-token-456","terminal":"always"}'
