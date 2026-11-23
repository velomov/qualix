import { Link } from "react-router-dom";
import { Anchor } from "@mantine/core";
import { Empty } from "../components/states";

export function NotFoundPage() {
  return (
    <Empty title="Page not found">
      <Anchor component={Link} to="/graph">
        Back to the graph
      </Anchor>
    </Empty>
  );
}
