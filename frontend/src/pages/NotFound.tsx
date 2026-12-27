import { Link } from "react-router-dom";
import { Empty } from "../components/ui";

export default function NotFound() {
  return (
    <Empty title="Page not found">
      <Link className="text-brand underline" to="/">
        Back to the Campaign Studio
      </Link>
    </Empty>
  );
}
