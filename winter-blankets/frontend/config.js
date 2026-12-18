// After deploying, paste your ApiUrl between the quotes (no slash at the end).
const AWS_API = "";
// On your laptop the app always uses the local server.
const onLaptop = ["localhost", "127.0.0.1"].includes(location.hostname);
window.API_BASE = onLaptop || !AWS_API ? "/api" : AWS_API;
