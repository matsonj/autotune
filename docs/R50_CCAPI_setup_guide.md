# Canon EOS R50 + CCAPI: setup guide (Step 1)

**Bottom line:** the EOS R50 supports Canon's Camera Control API (CCAPI) over Wi-Fi. It needs firmware **1.1.0 or later** (that release added CCAPI support) and a **one-time activation** with Canon's free activation tool. Latest R50 firmware is **1.5.0**, so update to that first.

Total time: about 30–45 minutes, plus however long Canon takes to approve the developer account (often same day, sometimes a few days).

---

## 1. Update the camera firmware

1. On the camera: **Menu → Wrench (Set-up) tab → Firmware** shows the current version.
2. If it's below 1.5.0, download the update from [Canon's R50 support page](https://www.usa.canon.com/support/p/eos-r50) (Drivers & Downloads → Firmware), copy it to the SD card and run it from the same Firmware menu. Use a fully charged battery.
   - Since firmware 1.4.0 the camera can also update itself over the internet.

## 2. Register for CCAPI with Canon (free)

1. Go to the **Canon Developer Community**: <https://developercommunity.usa.canon.com/> (US site; Canon has separate regional sites).
2. Create an account and sign up for the free tier. Confirm your email.
3. Once approved, open the **Camera Control API (CCAPI)** section and download:
   - **CCAPI Activation Tool** for Mac or Windows
   - **CCAPI Reference / API specification** (the full list of endpoints; useful for steps 2–3)

## 3. Activate CCAPI on the R50 (one time)

You need a **USB-C data cable** (some cables only charge, so if the tool can't see the camera, try another one) and a computer with internet access.

1. Turn the camera **off** and plug it into the computer.
2. Turn the camera **on**.
3. Launch **CCAPI Activation Tool** (on Mac, if it's blocked, allow it in System Settings → Privacy & Security). Quit EOS Utility / Image Capture / Photos first if they grab the camera.
4. Click **Execute Activation**, tick **I accept**, click **Next**, then **OK**.
5. Quit the tool, turn the camera off, unplug it.

Activation is permanent and survives firmware updates. You can delete the tool afterwards.

**Check:** on the camera, **Menu → Network (Wi-Fi) settings** should now show a **Camera Control API** item. If it doesn't, the activation didn't take, so run the tool again.

## 4. Connect the R50 to Wi-Fi in CCAPI mode

The R50 does CCAPI over **Wi-Fi only** (no wired LAN). There are two ways to connect. For testing from a laptop, use **A**.

### A. Join your home Wi-Fi (recommended)
Laptop/phone stay on your normal network and keep internet access.

1. **Menu → Network → Camera Control API**. Enter a nickname if asked.
2. While you're there: set **User authentication → Disable** for now (the test script doesn't send a password), and leave **HTTPS** disabled.
3. **Add connection → Add with wizard → (pick your network's SSID) → enter Wi-Fi password → IP address: Auto setting**.
4. The camera shows a URL such as `http://192.168.1.50:8080/ccapi`. **Write down the IP address**; the script needs it.
5. Leave the camera on that screen. Later you can reconnect with **Camera Control API → Connect**, or set **Auto connect** so it rejoins on power-up.

### B. Camera access point mode
The camera makes its own Wi-Fi network. Useful outdoors with no router.

1. **Camera Control API → Add connection → Add with wizard → Camera access point mode**.
2. Join the SSID shown on the camera from your laptop/phone using the password shown.
3. Use the URL/IP the camera shows (usually `192.168.1.2:8080`).
4. Downside: the connected device usually has no internet over that Wi-Fi. That's a problem for the iPhone app, which needs to reach the AI model. iOS normally falls back to cellular, but we'll need to handle this in step 3.

**Tips**
- Turn off **Auto power off** while testing (Menu → Wrench → Power saving), or the camera drops off the network.
- Keep the camera off the playback screen and out of the menus while the script runs. The camera reports "busy" (HTTP 503) otherwise.
- The R50's radio is 2.4 GHz. If your router hides 2.4 GHz behind one combined network name and the camera can't see it, enable a separate 2.4 GHz SSID.

## 5. Run the test script

Requirements: Python 3.8+ (built into macOS via `python3`), no extra packages.

```bash
python3 ccapi_test.py 192.168.1.50              # use your camera's IP
```

It will:
1. connect and list the camera's API endpoints
2. print model + firmware
3. print mode dial, shutter, aperture, ISO, exposure comp, white balance, and which values each currently accepts
4. download the newest photo on the card (for RAW files it saves the camera's JPEG preview instead of the 25 MB CR3)
5. bump ISO by one step, read it back, then restore it

Other options:
```bash
python3 ccapi_test.py 192.168.1.50 --set tv=1/250       # change shutter speed (restored afterwards)
python3 ccapi_test.py 192.168.1.50 --set av=f8.0 --keep # change aperture and leave it
python3 ccapi_test.py 192.168.1.50 --dump               # print raw JSON for every setting
```
Value formats match what the script prints in the "accepts" list (e.g. `1/250`, `f8.0`, `800`, `+1_1/3`, `daylight`).

**Take one photo before running it**, so there's something on the card to download. Put the mode dial on **M** for the first run.

Please send me the script's output from that first run. It tells us exactly which values your R50 accepts, which I'll build step 2 on.

---

## What CCAPI can change on the R50, and the limits

| Setting | API key | Readable | Changeable? |
|---|---|---|---|
| Shooting mode (dial) | `shootingmodedial` | Yes | **No.** It's a physical dial, so you set it by hand |
| Shutter speed | `tv` | Yes | In **M** and **Tv** |
| Aperture | `av` | Yes | In **M** and **Av** (and only within the lens's range) |
| ISO | `iso` | Yes | In **P, Tv, Av, M** |
| Exposure compensation | `exposure` | Yes | In **P, Tv, Av**; in **M** only when ISO is Auto |
| White balance | `wb` | Yes | In P/Tv/Av/M |
| Colour temperature (K) | `colortemperature` | Yes | When WB is set to colour temperature |
| Also available: drive mode, AF mode, metering, picture style, image quality, aspect ratio | various | Yes | Mostly in P/Tv/Av/M |
| Fire the shutter, live-view images, browse/download card contents | `shooting/control/...`, `shooting/liveview`, `contents` | Yes | Yes |

The key limits for the auto-tuning app:
- **The mode dial can't be turned from software.** In **A+ (Scene Intelligent Auto)** and **SCN / creative-filter** modes nearly everything is locked. The app should tell the user to put the dial on **M** (full control) or **Av/Tv** (partial).
- **What's allowed changes with the mode and lens.** Every setting comes with an `ability` list of currently valid values. The app (and the AI) should only ever pick from that list. The script already works this way.
- **The camera must be idle.** Menus, playback, or recording video cause "busy" errors.
- **Wi-Fi speed is modest.** Pulling the small preview (`?kind=display`) or a live-view frame is fast. Full RAW files are slow. Previews are all the AI needs.
- **Authentication/HTTPS:** fine off for development. We can turn on username/password before real use.

## Sources
- R50 firmware history (1.1.0 and 1.3.0 "add support for EDSDK/CCAPI"; 1.5.0 latest): [Canon Asia, R50 firmware 1.5.0](https://asia.canon/en/support/0401136402)
- R50 listed among CCAPI activation models: [Canon Japan API package page](https://personal.canon.jp/product/camera/software/api-package)
- Activation and Wi-Fi steps: [Canon CCAPI Operation Guide (PDF)](https://downloads.canon.com/sdk/CameraControlAPI_OperationGuide_EN.pdf)
- Mode restrictions (Tv/Av fail in the wrong priority mode): [Canomate docs](https://horshack-dpreview.github.io/Canomate/)
