# WiCAN Pro software for testing and analysis

19 December 2026, Hawaii · ToyotaScan development notes

**Start with MacStream for USB and Pitstop for analysis.** The first documents a working wired Toyota path on a different vehicle. The second separates data collection from trip analysis. Both are useful references while the adapter is unpowered. For this laptop, keep the current offline ELM tests and add tests against a local HTTP fixture if the installed firmware supports the relevant API. There is no reason to install a second vehicle poller.

## Which project solves which problem?

| Project and evidence | What we can learn | Boundary |
|---|---|---|
| [MacStream](https://github.com/inkstom/macstream/tree/a0f34e18d0e2d8df260393b2947ce824af088285) · [WiCAN tests](https://github.com/inkstom/macstream/blob/a0f34e18d0e2d8df260393b2947ce824af088285/internal/wican/client_test.go) | The author reports Toyota live data on a 2023 Tundra over WiCAN Pro v6 USB networking. The Go tests use a local HTTP server to mimic adapter responses. This is the closest match for testing software without a bench. | macOS application. USB networking carries HTTP here. Seeing serial ports would not establish that path. Other app functions can change vehicle state. |
| [MeatPi J2534 driver](https://github.com/meatpiHQ/wican-j2534-driver/tree/78f7ccffe3e30bf8974cf406eae85285dbf05579) | Official Windows pass-through implementation documents USB serial, USB networking, Wi-Fi and BLE, with link loss and queue overflow behavior. | A Windows DLL for compatible applications. It can forward writes. Keep it separate from the WSL acquisition process. |
| [WiCAN Pro Live CAN Monitor](https://github.com/djobes/WiCAN-Pro-Live-CAN-Monitor/tree/61a7d86de32939c62f1bde044a9bb0cbbf065cc7) | Python desktop view of changing bytes per CAN ID over SLCAN/TCP. A useful model for spotting changes and comparing timestamps. | Raw bus frames need interpretation. It does not establish a signal's units or ECU identity. |
| [WiCAN Data Logger](https://github.com/sbaliko/wican-data-logger/tree/f156d856efb194f83bace8d5ca0aa8559648c1b2) | Python HTTP polling of AutoPID values into timestamped CSV. The author reports testing with a 2021 Hyundai Ioniq Electric. | Requires configured adapter polling. Reading a cached value twice cannot establish two fresh ECU samples. |
| [Pitstop](https://github.com/Pr0zak/pitstop/tree/0ad09c5fb0783fb7fd599aaba7e8a56bd152cafb) · [tests](https://github.com/Pr0zak/pitstop/blob/0ad09c5fb0783fb7fd599aaba7e8a56bd152cafb/backend/tests/test_wican_health.py) | AutoPID over MQTT, mobile BLE bridge, FastAPI, trip history, fuel and maintenance views. Reconstructs trips after ingestion so late arrivals can be handled. | Its screenshots use synthetic data. A broker connection or a zero RPM sample cannot determine hybrid READY. |
| [AutoDiag WiCAN Pro](https://github.com/sirvan0010-alt/AutoDiag-WiCAN-Pro/tree/e0e22f0134bc428db80af92ba9516497483283c8) · [simulator](https://github.com/sirvan0010-alt/AutoDiag-WiCAN-Pro/blob/e0e22f0134bc428db80af92ba9516497483283c8/android/core/src/main/java/com/autodiag/core/transport/SimulatorWiCanTransport.kt) | Android/Kotlin project with separate TCP, deterministic simulation and replay transports. | Early development. The simulator produces ELM-style responses in process and does not exercise a real USB link. |
| [wican-cli](https://github.com/philipkocanda/wican-cli/tree/70f3bf91fc256e55f4563acc8ef55ea9f4795309) | Independent Python implementation of adapter status, configuration and log handling. | Management features can change settings. Check the exact installed firmware before considering interoperability. |
| [car-ingest](https://github.com/babraham123/car-ingest/blob/c5953bf29069773a63160ca717e3cde66db02df4/docs/wican-jsonl.md) and [HA log import](https://github.com/arunoruto/ha-wican-log-import/tree/31c8973a82c6a8f90281a2321bf87444eb11e00a) | Examples of importing SD-card data after a trip. Particularly useful if the laptop is absent. | The first format is a phone application's export. The second author explicitly reports testing generated logs only. Preserve originals and keep imports distinct from raw ToyotaScan exchanges. |

## Two useful comparisons outside WiCAN

- [Ircama ELM327-emulator](https://github.com/Ircama/ELM327-emulator/tree/84cd1c5a1a8fac3afede7c60be510840677b0a31) includes a Toyota Auris Hybrid example and Linux pseudo-terminals. It offers an independent way to test adapter text handling. It does not emulate WiCAN firmware.
- [ths-scan](https://github.com/pcopu/ths-scan/tree/fed14d09c8725d564276a386d4223b00e6b671a0) includes a 2008 Camry Hybrid data pack and logging over Mini-VCI. It is a lead for future reference comparisons. No identifiers, scales or procedures are assumed valid on the 2010 development car.

## Implications for ToyotaScan

1. Preserve the existing single acquisition owner. Time in a synthetic report should come from fresh, overlapping observations. Retain gaps, interrupted sessions and unsupported inputs.
2. Once the adapter is powered, record its revision, installed firmware, connector role and actual device class. Compare with [MeatPi's USB guidance](https://docs.meatpi.com/wican-pro/connectivity/usb-accessories/) for that firmware. Test host reachability independently of a diagnostic request. An HTTP client, ELM text client and J2534 client speak different protocols.
3. For later testing, use synthetic response fixtures for adapter identity, firmware mismatch, stale cached data, missing fields, timeouts and reconnects. A real adapter transcript and a trusted reference remain necessary before claiming support.

This was a source and documentation review. Repository search and file trees were screened across makes, with selected implementation and test files examined. Author reports are attributed above. No third-party vehicle software was executed, copied into the application or connected to hardware. The review found no verified end-to-end WiCAN Pro emulator for Windows USB enumeration, firmware and this exact car together. Check licenses separately before reusing code.
