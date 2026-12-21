const KEY = 'stt-passcode'
export const getPasscode = () => sessionStorage.getItem(KEY) ?? ''
export const setPasscode = (value: string) => sessionStorage.setItem(KEY, value)

export const PASSCODE_REQUIRED = 'passcode-required'
export const requestPasscode = () => window.dispatchEvent(new Event(PASSCODE_REQUIRED))
