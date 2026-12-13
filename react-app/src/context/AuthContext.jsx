import { createContext, useContext, useState, useEffect, useCallback } from 'react';

const AuthContext = createContext();

export const useAuth = () => useContext(AuthContext);

const decodeTokenPayload = (jwtToken) => {
  if (!jwtToken || typeof jwtToken !== 'string' || jwtToken.split('.').length < 2) {
    return null;
  }

  try {
    const base64Url = jwtToken.split('.')[1];
    const base64 = base64Url.replace(/-/g, '+').replace(/_/g, '/');
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split('')
        .map((c) => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
        .join('')
    );
    return JSON.parse(jsonPayload);
  } catch (e) {
    console.error("Internal JWT string decode failure handled gracefully:", e);
    return null;
  }
};

const isTokenUsable = (decoded) => {
  if (!decoded || typeof decoded !== 'object') return false;
  if (!decoded.sub || decoded.token_version === undefined || decoded.token_version === null) {
    return false;
  }
  if (typeof decoded.exp === 'number' && decoded.exp * 1000 <= Date.now()) {
    return false;
  }
  return true;
};

const clearAuthStorage = () => {
  localStorage.removeItem('chess-club-jwt');
  localStorage.removeItem('logged_in_user_email');
  localStorage.removeItem('chess-club-role');
  localStorage.removeItem('chess_club_cache_profile');
  localStorage.removeItem('chess_club_cache_blogs');
  localStorage.removeItem('chess_club_cache_events');
  localStorage.removeItem('chess_club_cache_gallery');
};

const getInitialAuthState = () => {
  const storedToken = localStorage.getItem('chess-club-jwt');
  const storedEmail = localStorage.getItem('logged_in_user_email');
  if (!storedToken) {
    return { isLoggedIn: false, token: null, user: null };
  }

  const decoded = decodeTokenPayload(storedToken);
  if (!isTokenUsable(decoded)) {
    clearAuthStorage();
    return { isLoggedIn: false, token: null, user: null };
  }

  const tokenSaysAdmin =
    decoded.is_admin === 1 ||
    decoded.is_admin === true ||
    decoded.isAdmin === true ||
    decoded.admin === true ||
    decoded.role === 'admin' ||
    decoded.role === 'secretary';

  return {
    isLoggedIn: true,
    token: storedToken,
    user: {
      id: decoded.user_id ?? null,
      email: decoded.email || decoded.sub || storedEmail,
      is_admin: tokenSaysAdmin,
    },
  };
};

export const AuthProvider = ({ children }) => {
  const [authState, setAuthState] = useState(getInitialAuthState);

  const logout = useCallback(() => {
    clearAuthStorage();
    setAuthState({ isLoggedIn: false, token: null, user: null });
  }, []);

  const login = useCallback((jwtToken) => {
    const decoded = decodeTokenPayload(jwtToken);
    if (!isTokenUsable(decoded)) {
      logout();
      return;
    }

    localStorage.setItem('chess-club-jwt', jwtToken);
    const storedEmail = localStorage.getItem('logged_in_user_email');
    const tokenSaysAdmin =
      decoded.is_admin === 1 ||
      decoded.is_admin === true ||
      decoded.isAdmin === true ||
      decoded.admin === true ||
      decoded.role === 'admin' ||
      decoded.role === 'secretary';

    setAuthState({
      isLoggedIn: true,
      token: jwtToken,
      user: {
        id: decoded.user_id ?? null,
        email: decoded.email || decoded.sub || storedEmail,
        is_admin: tokenSaysAdmin,
      },
    });
  }, [logout]);

  // Automatically log out when the JWT expires or when returning to an expired tab
  useEffect(() => {
    if (!authState.token) return undefined;

    const decoded = decodeTokenPayload(authState.token);
    if (!isTokenUsable(decoded)) {
      const immediateTimer = setTimeout(logout, 0);
      return () => clearTimeout(immediateTimer);
    }

    let expiryTimer;
    if (typeof decoded.exp === 'number') {
      const msUntilExpiry = decoded.exp * 1000 - Date.now();
      if (msUntilExpiry > 0 && msUntilExpiry < 2147483647) {
        expiryTimer = setTimeout(logout, msUntilExpiry);
      }
    }

    const handleVisibilityOrFocus = () => {
      const current = localStorage.getItem('chess-club-jwt');
      if (!current || !isTokenUsable(decodeTokenPayload(current))) {
        logout();
      }
    };

    window.addEventListener('focus', handleVisibilityOrFocus);
    document.addEventListener('visibilitychange', handleVisibilityOrFocus);
    return () => {
      if (expiryTimer) clearTimeout(expiryTimer);
      window.removeEventListener('focus', handleVisibilityOrFocus);
      document.removeEventListener('visibilitychange', handleVisibilityOrFocus);
    };
  }, [authState.token, logout]);

  return (
    <AuthContext.Provider
      value={{
        isLoggedIn: authState.isLoggedIn,
        token: authState.token,
        user: authState.user,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};
