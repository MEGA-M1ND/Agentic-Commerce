# Protocol Notes

Recorded 2026-08-12. These are the protocol assumptions this codebase relies on,
verified against official/primary sources at the time of writing. x402 is under
active development (the x402 Foundation moved under the Linux Foundation in 2026)
so re-verify before trusting these if much time has passed.

## Sources checked

- [coinbase/x402 GitHub](https://github.com/coinbase/x402) — reference implementation, org of record
- [x402-specification-v2.md](https://github.com/coinbase/x402/blob/main/specs/x402-specification-v2.md) — wire format
- [Coinbase Developer Platform: x402 quickstart for sellers](https://docs.cdp.coinbase.com/x402/quickstart-for-sellers)
- [Coinbase Developer Platform: x402 buyer quickstart](https://docs.cdp.coinbase.com/x402/buyer/quickstart)
- [docs.x402.org — HTTP 402 core concept](https://docs.x402.org/core-concepts/http-402)
- [x402 on PyPI](https://pypi.org/project/x402/) — official Python SDK, x402 Foundation, v2.19.0 as of 2026-08-11, requires Python 3.10+
- [Coinbase: Introducing x402](https://www.coinbase.com/developer-platform/discover/launches/x402)

## Wire flow (v2 spec)

1. Client requests a resource. Server responds `402 Payment Required` with a JSON body:
   - `x402Version` (currently `2`)
   - `error` — human-readable reason
   - `resource` — `{url, description, mimeType}`
   - `accepts` — array of `PaymentRequirements`: `{scheme, network, amount, asset, payTo, maxTimeoutSeconds, extra}`
   - `extensions` — optional
2. Client picks one `PaymentRequirements` entry, builds a `PaymentPayload`:
   - `x402Version`, `resource`, `accepted` (the chosen requirement), `payload` (scheme-specific — for the EVM
     "exact" scheme this is an EIP-3009 `transferWithAuthorization` signature: `from`, `to`, `value`, `validAfter`,
     `validBefore`, `nonce`, `signature`), `extensions`.
   - This is base64-encoded and sent back on retry in the **`X-PAYMENT`** request header.
3. Server (via a **facilitator**) verifies the payment authorization (`POST /verify` — signature/funds check,
   no chain write) and, if valid, settles it (`POST /settle` — broadcasts/executes). `GET /supported` on the
   facilitator lists supported scheme/network/signer combinations.
4. Server returns `200 OK` with the resource, plus an **`X-PAYMENT-RESPONSE`** header: base64 JSON describing
   settlement outcome (success/fail, transaction reference).

## Networks

CAIP-2 identifiers. Confirmed live in the spec: `eip155:8453` (Base mainnet), `eip155:84532` (Base Sepolia,
the standard EVM testnet for this protocol), `eip155:43114` / `eip155:43113` (Avalanche main/Fuji), plus
Solana mainnet and devnet CAIP-2 IDs. Base Sepolia is the de facto default testnet used in Coinbase's own
quickstarts.

## Scheme

The dominant scheme is `"exact"` — fixed-price, gasless transfer via EIP-3009 `transferWithAuthorization`
(EVM) or `TransferChecked` (Solana). The buyer never pays gas; the facilitator relays the signed authorization.

## Official SDK

`pip install "x402[httpx]"` (or `uv add x402[httpx]`), x402 Foundation, Python ≥3.10. Provides
`x402Client`/`x402ClientSync`, scheme adapters (`ExactEvmScheme`, `ExactSvmScheme`, `ExactTvmScheme`), and
framework middleware for FastAPI/Flask servers plus an `HTTPFacilitatorClient`.

## What a *real* testnet run requires (and why we didn't do that for Experiment 1)

The documented buyer flow uses a **Coinbase Developer Platform (CDP) managed wallet**:

- `CDP_API_KEY_ID`, `CDP_API_KEY_SECRET`, `CDP_WALLET_SECRET` env vars (CDP account required)
- The CDP SDK provisions/holds the EVM account; the agent never handles a raw private key
- Testnet USDC funding via `cdp.evm.request_faucet(address=..., network="base-sepolia", token="usdc")`
  or the CDP Portal faucet UI
- A facilitator: either the CDP-hosted facilitator (requires the API key above) or the public
  no-signup `https://x402.org/facilitator` for quick testing

None of those credentials exist in this environment, and creating a CDP account is a step only the user
can take (account creation, faucet funding). Per the project's security rules we do not request, generate,
or store real wallet private keys, and we never auto-fund a wallet.

**Fallback used for Experiment 1**: a local mock seller + local mock facilitator (`app/seller_mock/`),
speaking the real v2 wire shapes (402 body schema, `X-PAYMENT` / `X-PAYMENT-RESPONSE` headers, base64 JSON
payloads, CAIP-2-shaped network id) but settling against an in-memory ledger instead of a real chain. The
signing scheme is **not** EIP-3009/secp256k1 — it's an HMAC-SHA256 authorization over the same field set
(`from`, `to`, `value`, `asset`, `nonce`, `validAfter`, `validBefore`), keyed by a locally generated,
testnet-only secret. This avoids pulling in native-crypto build dependencies (`coincurve`/Rust toolchain)
that are unreliable to install in this sandboxed Windows environment, while still exercising the entire
protocol state machine (challenge → build payload → verify → settle → retry → receipt) and the audit/policy
layers that sit on top of it.

`app/payments/client.py` is written against the same interface the real `x402` SDK would expose, so swapping
the mock facilitator for the CDP-hosted one later is a matter of implementing a second `Facilitator` class,
not rewriting the experiment.

## Addendum: real CDP/Base Sepolia run, 2026-08-12

The "what a real testnet run requires" section above was written before we had CDP credentials. Later the
same day the user supplied real `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET`/`CDP_WALLET_SECRET` and we ran the
real path (see `docs/experiment-log.md`'s "Real-infrastructure variant" section for full detail). Corrections
and confirmations to the notes above, now that this has actually been exercised:

- **Confirmed accurate:** `CdpClient()` reads the three env vars automatically; `cdp.evm.get_or_create_account()`,
  `cdp.evm.request_faucet(address, network="base-sepolia", token="usdc")`, and `cdp.evm.list_token_balances()`
  all behave exactly as the docs describe. The official `x402` package's `x402HttpxClient` +
  `register_exact_evm_client(client, signer, networks="eip155:84532")` correctly builds and signs a real
  EIP-3009 `transferWithAuthorization` payload and drives the full 402→pay→retry cycle transparently.
- **Header names in the wild differ slightly from the spec doc's naming**: Coinbase's own demo deployment
  sends the 402 challenge in a `payment-required` response header (base64 JSON), not a JSON body with an
  `accepts` array (the body was `{}`) — the SDK's client handles this transparently, but anyone parsing 402
  responses by hand (as our mock does, deliberately, for pedagogical transparency) needs to check both the
  body and this header.
- **New finding, not something the docs would tell you**: against the real, Coinbase-hosted facilitator, 4
  consecutive real payment attempts against the official demo resource all failed at the settlement step
  with `nonce too low` from the facilitator's own relayer account — our signed authorization was accepted
  every time (verify succeeded), only the on-chain broadcast (settle) failed, and no funds were ever
  deducted. This looks like relayer-nonce contention under concurrent load on a shared public demo, not a
  bug in this codebase. See `docs/experiment-log.md` for the full nonce table and analysis.

## Open questions to re-check later

- Whether `X-PAYMENT-RESPONSE` is mandatory on non-200 (failed settlement) responses — spec text was
  ambiguous in the sources checked.
- Exact CDP facilitator pricing/rate limits for production use.
- Bazaar discovery API (`/list` endpoint) shape — relevant for Experiment 4 (procurement router), not needed yet.
