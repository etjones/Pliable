/** The pop-ups that open by themselves (the alpha notice, the Getting started card and the first-use tips) can be turned off with
 *  `VITE_NO_STARTUP_PROMPTS=1`, set when the development server starts, in development builds only (captures and agents' own
 *  servers use it). Nothing is saved, so a start without it shows them again; the hint line and the Getting started entry in the menu stay. */
export const startupPromptsDisabled = (dev: boolean, flag: string | undefined): boolean => dev && flag === "1";
