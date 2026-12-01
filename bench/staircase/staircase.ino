// A staircase for a meter bench, for an Arduino Mega 2560.
//
// One PWM pin, filtered outside the board by 1 kOhm in series and 100 uF to ground, holds each of 17 levels
// for 8 s: up from 0 to the supply in steps of 16/255 of it, back down, then 20 s at zero, and round again
// (33 levels and the rest: 284 s). Nothing is
// read and nothing is sent: two multimeters logged with `fnlink.py meter --second-meter` see the levels, and
// `fnlink.py steps` finds them in the log by themselves.
//
// The filter's resistor is all that stands between the pin and whatever the output is connected to: the
// most the pin can be asked for is the supply over 1 kOhm, 5 mA.

const int OUT_PIN = 5;                   // OC3A: Timer 3 on a Mega 2560
const unsigned long HOLD_MS = 8000;      // each level
const unsigned long REST_MS = 20000;     // at zero, between rounds
const int LEVELS = 16;                   // steps from zero to the supply

void level(int sixteenths) {
  // analogWrite(255) is the pin held high and analogWrite(0) held low: no ripple at the two ends
  analogWrite(OUT_PIN, sixteenths >= LEVELS ? 255 : sixteenths * (256 / LEVELS));
  digitalWrite(LED_BUILTIN, sixteenths % 2);     // the board's LED changes with every level
}

void setup() {
  pinMode(OUT_PIN, OUTPUT);
  pinMode(LED_BUILTIN, OUTPUT);
#if defined(TCCR3B)
  // Timer 3 without prescaler: about 31 kHz instead of 490 Hz, far above the filter's 1.6 Hz corner
  TCCR3B = (TCCR3B & 0xF8) | 0x01;
#endif
  level(0);
}

void loop() {
  for (int k = 0; k <= LEVELS; k++) {
    level(k);
    delay(HOLD_MS);
  }
  for (int k = LEVELS - 1; k >= 0; k--) {
    level(k);
    delay(HOLD_MS);
  }
  delay(REST_MS);
}
