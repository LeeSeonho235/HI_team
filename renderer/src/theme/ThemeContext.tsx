import { createContext, useContext } from "react";
import { PALETTES, DEFAULT_THEME_ID, type Theme } from "./palettes";

// Scene 이 팔레트를 정해 내려보낸다. Provider 밖(예: TitleBullets 컴포지션)에서는 기본 팔레트.
const ThemeContext = createContext<Theme>(PALETTES[DEFAULT_THEME_ID]);

export const ThemeProvider = ThemeContext.Provider;
export const useTheme = () => useContext(ThemeContext);
