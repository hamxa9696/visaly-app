import { PageHeader } from "../components/ui";
import ResultsReview from "../components/ResultsReview";

/** Your strategy: the one in force, the analysis that suggests what to change next, and the
 *  past analyses. Running an analysis and implementing its changes is the only way it changes. */
export default function Strategy() {
  return (
    <div className="max-w-5xl">
      <PageHeader title="Your strategy" sub="The strategy your applications follow now, how it is doing, and what the latest analysis of your results says to change." />
      <ResultsReview />
    </div>
  );
}
