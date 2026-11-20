import { authConfig, currentUser } from "@/lib/auth";
import { dictionary, type Locale } from "@/lib/i18n";

// "Log in" / "e-mail · Log out" in the top bar. Hidden when the watchlist login isn't configured (e.g. locally).
export default async function AuthLink({ lang }: { lang: Locale }) {
  const [config, user] = await Promise.all([authConfig(), currentUser()]);
  if (!config.enabled) return null;
  const t = dictionary(lang).auth;
  return user ? (
    <span className="auth-link">
      <span className="auth-email">{user.email}</span>
      {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- full-page navigation: OAuth leaves the site, and prefetching /auth/logout would log people out */}
      <a href="/auth/logout">{t.logout}</a>
    </span>
  ) : (
     
    <a className="auth-link" href={`/auth/login?returnTo=/${lang}`}>{t.login}</a>
  );
}
