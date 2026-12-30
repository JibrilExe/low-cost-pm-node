// envStation: PMS7003 particle sensor + M5Stack PDM Unit (SPM1423 mic) on one ESP32.
// Prints everything on USB Serial (115200) as CSV lines with a prefix, all on the same millis() clock:
//   PMS,t_ms,pm1,pm25,pm10,pm1_cf1,pm25_cf1,pm10_cf1,n03,n05,n10,n25,n50,n100     (~1 per second)
//   MIC,t_ms,rms_dbfs,low_dbfs,peak,b63,b125,b250,b500,b1k,b2k,b4k,b8k   (every MIC_WINDOW_MS)
//       bXX = octave-band level in dBFS around XX Hz (spectrum shape)
//   AHT,t_ms,temp_c,rh_pct                                                        (every AHT_PERIOD_MS)
//
// Wiring (ESP32 DevKit):
//   PMS7003   5V -> 5V (VIN), GND -> GND, TX -> GPIO35.  RX / SET / RST unconnected.
//   PDM Unit  red 5V -> 5V (VIN), black GND -> GND, DAT -> GPIO34, CLK -> GPIO26.
//             (the unit has its own 3.3 V regulator; its DAT/CLK are 3.3 V logic)
//   AHT21B    VCC -> 3.3V (NOT 5V: the module's I2C pull-ups go to its VCC), GND -> GND,
//             SDA -> GPIO21, SCL -> GPIO22. I2C address 0x38.
//
// Mic numbers: 16 kHz, DC removed. rms_dbfs = whole band, low_dbfs = below ~300 Hz (engines/tyres sit
// there, speech and birds mostly above), peak = largest |sample| in the window (32767 = clipping).
// dBFS is relative (0 = full scale), not calibrated dB SPL.
// Needs ESP32 Arduino core 3.x (ESP_I2S library).
#include <Arduino.h>
#include <ESP_I2S.h>
#include <Wire.h>

#define SDA_PIN      21
#define SCL_PIN      22
#define AHT_ADDR     0x38
#define AHT_PERIOD_MS 2000               // AHT21 datasheet: measure at most every ~2 s (self-heating)

#define PMS_RX_PIN   35
#define PMS_BAUD     9600
#define MIC_CLK_PIN  26
#define MIC_DAT_PIN  34                  // input-only pin is fine: the mic drives it

#define MIC_RATE       16000
#define MIC_WINDOW_MS  100               // one MIC line per window
#define MIC_LOW_HZ     300.0f            // corner of the "low band" (traffic) filter
#define MIC_SETTLE_MS  500               // ignore the first samples after start (PDM filter settling)

I2SClass mic;

// ---------------- PMS7003 ----------------
static uint8_t  frame[32];
static uint8_t  idx = 0;
static uint32_t lastFrameMs = 0, bytesSeen = 0, badFrames = 0;

static uint16_t word16(int i) { return (uint16_t)frame[i] << 8 | frame[i + 1]; }

static void handleFrame() {
  uint16_t sum = 0;
  for (int i = 0; i < 30; i++) sum += frame[i];
  if (sum != word16(30)) { badFrames++; return; }   // checksum wrong: drop
  lastFrameMs = millis();
  Serial.printf("PMS,%lu,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u\n", (unsigned long)lastFrameMs,
                word16(10), word16(12), word16(14),       // atmospheric pm1, pm2.5, pm10 (use these)
                word16(4), word16(6), word16(8),          // CF=1
                word16(16), word16(18), word16(20), word16(22), word16(24), word16(26));  // counts / 0.1 L
}

static void pollPms() {
  while (Serial2.available()) {
    uint8_t b = Serial2.read();
    bytesSeen++;
    // sync on the 0x42 0x4D header, frame length must be 28
    if (idx == 0 && b != 0x42) continue;
    if (idx == 1 && b != 0x4D) { idx = (b == 0x42) ? 1 : 0; continue; }
    frame[idx++] = b;
    if (idx == 4 && word16(2) != 28) { idx = 0; continue; }
    if (idx == 32) { handleFrame(); idx = 0; }
  }

  // nothing good for 3 s: say why
  static uint32_t lastWarn = 0;
  uint32_t now = millis();
  if (now - lastFrameMs > 3000 && now - lastWarn > 3000) {
    lastWarn = now;
    if (bytesSeen == 0)
      Serial.println("# PMS: no bytes on GPIO35: check PMS TX -> 35, 5V, GND, fan spinning?");
    else
      Serial.printf("# PMS: %lu bytes but no valid frame (bad checksums %lu)\n",
                    (unsigned long)bytesSeen, (unsigned long)badFrames);
  }
}

// ---------------- microphone ----------------
static float    dc = 0, lp = 0;                   // filter states
static float    aDc, aLp;                         // filter coefficients
static double   sumSq = 0, sumSqLow = 0;
static int32_t  peak = 0;
static uint32_t nSamples = 0, winStart = 0, micStart = 0, micReads = 0;

static float dbfs(double meanSq) {
  if (meanSq <= 0) return -120.0f;
  return 20.0f * log10f(sqrtf((float)meanSq) / 32768.0f);
}

// Octave bands (spectrum shape): 1024-point FFT (64 ms, Hann window) on the DC-free signal,
// power per band averaged over the FFT frames finished inside each MIC window. Same dBFS scale as rms.
#define FFT_N  1024
#define NBANDS 8
static const float BAND_FC[NBANDS] = {63, 125, 250, 500, 1000, 2000, 4000, 8000};
static float    fre[FFT_N], fim[FFT_N], hann[FFT_N];
static int      fftFill = 0, bandLo[NBANDS], bandHi[NBANDS];   // FFT bins [lo, hi) per band
static double   bandSum[NBANDS];
static uint32_t fftFrames = 0;

static void fftSetup() {
  float binHz = (float)MIC_RATE / FFT_N;
  for (int i = 0; i < FFT_N; i++) hann[i] = 0.5f - 0.5f * cosf(2.0f * PI * i / (FFT_N - 1));
  for (int b = 0; b < NBANDS; b++) {
    bandLo[b] = (int)ceilf(BAND_FC[b] / sqrtf(2.0f) / binHz);
    bandHi[b] = min((int)(BAND_FC[b] * sqrtf(2.0f) / binHz) + 1, FFT_N / 2);
  }
}

static void fft(float *re, float *im, int n) {             // in-place radix-2
  for (int i = 1, j = 0; i < n; i++) {
    int bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { float t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
  }
  for (int len = 2; len <= n; len <<= 1) {
    float ang = -2.0f * PI / len, wr = cosf(ang), wi = sinf(ang);
    for (int i = 0; i < n; i += len) {
      float cr = 1, ci = 0;
      for (int k = 0; k < len / 2; k++) {
        int a = i + k, b = a + len / 2;
        float tr = re[b] * cr - im[b] * ci, ti = re[b] * ci + im[b] * cr;
        re[b] = re[a] - tr; im[b] = im[a] - ti;
        re[a] += tr;        im[a] += ti;
        float t = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = t;
      }
    }
  }
}

static void fftPush(float y) {
  fre[fftFill] = y * hann[fftFill];
  fim[fftFill] = 0;
  if (++fftFill < FFT_N) return;
  fftFill = 0;
  fft(fre, fim, FFT_N);
  const double norm = 2.0 / ((double)FFT_N * FFT_N * 0.375);   // one-sided, Hann power loss -> mean square
  for (int b = 0; b < NBANDS; b++) {
    double s = 0;
    for (int k = bandLo[b]; k < bandHi[b]; k++) s += (double)fre[k] * fre[k] + (double)fim[k] * fim[k];
    bandSum[b] += s * norm;
  }
  fftFrames++;
}

static void pollMic() {
  int16_t buf[256];                               // 16 ms of audio at 16 kHz
  size_t n = mic.readBytes((char *)buf, sizeof(buf)) / 2;
  if (n == 0) return;
  micReads++;
  uint32_t now = millis();
  if (now - micStart < MIC_SETTLE_MS) { winStart = now; return; }

  for (size_t i = 0; i < n; i++) {
    float x = buf[i];
    dc += aDc * (x - dc);                         // ~10 Hz running mean = DC offset
    float y = x - dc;
    lp += aLp * (y - lp);                         // one-pole low-pass, MIC_LOW_HZ
    sumSq += (double)y * y;
    sumSqLow += (double)lp * lp;
    int32_t a = abs((int32_t)buf[i]);
    if (a > peak) peak = a;
    fftPush(y);
  }
  nSamples += n;

  if (now - winStart >= MIC_WINDOW_MS) {
    float rms = dbfs(sumSq / nSamples);
    char line[160];
    int len = snprintf(line, sizeof(line), "MIC,%lu,%.1f,%.1f,%ld", (unsigned long)now, rms,
                       dbfs(sumSqLow / nSamples), (long)peak);
    for (int b = 0; b < NBANDS; b++) {
      len += snprintf(line + len, sizeof(line) - len, ",%.1f", fftFrames ? dbfs(bandSum[b] / fftFrames) : -120.0f);
      bandSum[b] = 0;
    }
    fftFrames = 0;
    Serial.println(line);
    static uint32_t lastFlatWarn = 0;
    if (rms < -100.0f && now - lastFlatWarn > 2000) {   // a working mic never reads this quiet
      lastFlatWarn = now;
      Serial.println("# MIC: flat signal (all samples equal): check DAT -> 34 and 5V");
    }
    sumSq = sumSqLow = 0;
    peak = 0;
    nSamples = 0;
    winStart = now;
  }
}

// ---------------- AHT21B temperature / humidity ----------------
// Non-blocking: start a measurement, come back 80 ms later for the result.
static bool     ahtOk = false, ahtBusy = false;
static uint32_t ahtStartMs = 0, ahtLastMs = 0, ahtErrors = 0;

static uint8_t ahtCrc(const uint8_t *d, int n) {          // CRC-8, poly 0x31, init 0xFF
  uint8_t c = 0xFF;
  for (int i = 0; i < n; i++) {
    c ^= d[i];
    for (int b = 0; b < 8; b++) c = (c & 0x80) ? (c << 1) ^ 0x31 : c << 1;
  }
  return c;
}

static bool ahtWrite(uint8_t a, uint8_t b, uint8_t c) {
  Wire.beginTransmission(AHT_ADDR);
  Wire.write(a); Wire.write(b); Wire.write(c);
  return Wire.endTransmission() == 0;
}

static bool ahtBegin() {
  delay(40);                                              // power-up time
  if (Wire.requestFrom(AHT_ADDR, 1) != 1) return false;   // no answer at 0x38
  uint8_t status = Wire.read();
  if ((status & 0x08) == 0) {                             // not calibrated: send the init command
    ahtWrite(0xBE, 0x08, 0x00);
    delay(10);
  }
  return true;
}

static void pollAht() {
  if (!ahtOk) return;
  uint32_t now = millis();
  if (!ahtBusy) {
    if (now - ahtLastMs < AHT_PERIOD_MS) return;
    ahtLastMs = now;
    if (ahtWrite(0xAC, 0x33, 0x00)) { ahtBusy = true; ahtStartMs = now; }   // trigger measurement
    else ahtErrors++;
    return;
  }
  if (now - ahtStartMs < 80) return;                      // conversion takes ~80 ms

  uint8_t d[7];
  if (Wire.requestFrom(AHT_ADDR, 7) != 7) { ahtErrors++; ahtBusy = false; return; }
  for (int i = 0; i < 7; i++) d[i] = Wire.read();
  if (d[0] & 0x80) { if (now - ahtStartMs > 300) { ahtErrors++; ahtBusy = false; } return; }  // still busy
  ahtBusy = false;
  if (ahtCrc(d, 6) != d[6]) { ahtErrors++; return; }

  uint32_t rawH = ((uint32_t)d[1] << 12) | ((uint32_t)d[2] << 4) | (d[3] >> 4);
  uint32_t rawT = ((uint32_t)(d[3] & 0x0F) << 16) | ((uint32_t)d[4] << 8) | d[5];
  float rh = rawH * 100.0f / 1048576.0f;
  float tc = rawT * 200.0f / 1048576.0f - 50.0f;
  Serial.printf("AHT,%lu,%.2f,%.2f\n", (unsigned long)now, tc, rh);
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Wire.begin(SDA_PIN, SCL_PIN, 100000);
  ahtOk = ahtBegin();
  Serial.printf("# AHT21B at 0x38: %s\n", ahtOk ? "OK" : "NOT FOUND (check 3.3V, SDA 21, SCL 22)");
  Serial2.begin(PMS_BAUD, SERIAL_8N1, PMS_RX_PIN, -1);   // receive only

  aDc = 1.0f - expf(-2.0f * PI * 10.0f / MIC_RATE);
  aLp = 1.0f - expf(-2.0f * PI * MIC_LOW_HZ / MIC_RATE);
  fftSetup();
  mic.setPinsPdmRx(MIC_CLK_PIN, MIC_DAT_PIN);
  mic.setTimeout(50);
  bool micOk = mic.begin(I2S_MODE_PDM_RX, MIC_RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO);
  micStart = winStart = millis();

  Serial.printf("# envStation: PMS on GPIO35, mic CLK GPIO26 / DAT GPIO34, mic %s\n",
                micOk ? "OK" : "FAILED to start");
  Serial.println("# PMS,t_ms,pm1,pm25,pm10,pm1_cf1,pm25_cf1,pm10_cf1,n03,n05,n10,n25,n50,n100");
  Serial.println("# MIC,t_ms,rms_dbfs,low_dbfs,peak,b63,b125,b250,b500,b1k,b2k,b4k,b8k");
  Serial.println("# AHT,t_ms,temp_c,rh_pct");
}

void loop() {
  pollMic();          // blocks ~16 ms per call while audio arrives; the PMS UART buffers meanwhile
  pollPms();
  pollAht();

  static uint32_t lastAhtErrors = 0;
  if (ahtErrors != lastAhtErrors) {
    lastAhtErrors = ahtErrors;
    Serial.printf("# AHT: read error (%lu so far)\n", (unsigned long)ahtErrors);
  }

  // mic gives no data at all for 2 s: say so
  static uint32_t lastMicCheck = 0, lastMicReads = 0;
  uint32_t now = millis();
  if (now - lastMicCheck > 2000) {
    if (micReads == lastMicReads) Serial.println("# MIC: no audio data: check CLK -> 26, DAT -> 34, 5V");
    lastMicReads = micReads;
    lastMicCheck = now;
  }
}
