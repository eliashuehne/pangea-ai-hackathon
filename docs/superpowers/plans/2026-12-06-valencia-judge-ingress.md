# Give judges a restricted hosted entry point

1. Inventory project and Planner routes and reproduce the missing judge listener in a disposable nginx setup.
2. Publish a loopback judge listener that forwards reads and Planner simulation while blocking other API changes. Keep the existing team listener.
3. Verify both listeners against a disposable upstream and exercise the real twin and Planner through the restricted listener. Document the separate owner-controlled Tailscale cutover.
