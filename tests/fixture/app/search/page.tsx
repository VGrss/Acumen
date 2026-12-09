export default function SearchPage() {
  posthog.capture('search_performed');
  return <button aria-label="Search">Search</button>;
}
