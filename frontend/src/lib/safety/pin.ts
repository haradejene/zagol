/** PIN rules shared by registration, the lock screen and settings. Returns an i18n key or null. */
export const MIN_PIN_LENGTH = 6;

export function pinProblem(pin: string, confirm: string = pin, duress = ""): string | null {
  if (pin.trim().length < MIN_PIN_LENGTH) return "lock.tooShort";
  if (pin !== confirm) return "lock.mismatch";
  if (duress) {
    if (duress.trim().length < MIN_PIN_LENGTH) return "lock.tooShort";
    if (duress === pin) return "lock.sameAsDuress";
  }
  return null;
}
