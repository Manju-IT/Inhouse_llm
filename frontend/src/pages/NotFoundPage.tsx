import { Link } from "react-router-dom";

export default function NotFoundPage() {
  return (
    <div className="max-w-xl mx-auto mt-16 text-center">
      <h1 className="text-2xl font-semibold mb-2">Page not found</h1>
      <p className="text-fg-muted mb-4">
        The page you requested does not exist.
      </p>
      <Link to="/assistant" className="text-accent underline text-sm">
        Return to Assistant
      </Link>
    </div>
  );
}