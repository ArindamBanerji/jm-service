import { IntegrationDiagram } from "../components/IntegrationDiagram";
const sources = {
  outcomes:
    "https://www.cdkglobal.com/insights/evaluate-ai-dealerships-focus-outcomes-not-features",
  attendance:
    "https://news.dealershipguy.com/p/broken-service-scheduling-is-costing-dealers-big-time-here-s-how-some-are-closing-the-gaps",
  solera:
    "https://www.solera.com/blog/missed-appointments-are-costing-you-money-how-service-suite-can-boost-your-dealerships-revenue/",
  aiva: "https://www.cdkglobal.com/media-center/cdk-showcases-automotive-retail-leadership-nada-2026",
  study: "https://www.cdkglobal.com/insights/ai-dealership-2026",
  adoption:
    "https://usedcarnews.com/cs/auto-econ-news/ai-adoption-grows-at-dealerships-but-expectations-are-changing",
  tekion: "https://tekion.com/tekionone2026recap",
  nada: "https://www.nada.org/media/4694/download",
};
export function GapScreen() {
  return (
    <>
      <div className="intro">
        <h1>
          AIVA Schedules. <span>But Does It Learn?</span>
        </h1>
        <p>
          A booking fills the calendar. A customer who shows up fills a service
          bay.
        </p>
      </div>
      <section className="overview-strip" aria-label="Industry benchmarks">
        <div>
          <span>Missed appointments</span>
          <b>20–24%</b>
          <small>
            Service bookings · <a href={sources.attendance}>Solera via CDG</a>
          </small>
        </div>
        <div>
          <span>Lost revenue / rooftop</span>
          <b>$1M+</b>
          <small>
            Annual industry estimate · <a href={sources.attendance}>CDG</a>
          </small>
        </div>
        <div>
          <span>Piazza show rate</span>
          <b>~85%</b>
          <small>
            Dealer case study · <a href={sources.attendance}>CDG</a>
          </small>
        </div>
        <div>
          <span>Store-level show-rate comparisons</span>
          <b>0 published</b>
          <small>
            In these releases · <a href={sources.aiva}>CDK</a> /{" "}
            <a href={sources.tekion}>Tekion</a>
          </small>
        </div>
      </section>
      <div className="two-panel sales-panels">
        <article className="card panel">
          <h2>Today’s AIVA</h2>
          <p>
            AIVA handles calls, schedules around the clock and follows up. CDK
            reports 25% more appointment scheduling in Modern Retail. Which
            additional bookings became visits? Would the same fleet customer get
            a different slot at store #15,000 than at store #1?{" "}
            <a href={sources.aiva}>CDK at NADA</a>
          </p>
          <p>
            Tekion introduced T1 Pro and three new specialist agents at Tekion
            One. Neither release gives a store-by-store comparison of attendance
            after a recommendation. <a href={sources.tekion}>Tekion One</a>
          </p>
        </article>
        <article className="card panel">
          <h2>AIVA + JM</h2>
          <ol>
            <li>
              AIVA offers an appointment. JM scores the eligible slots for that
              store.
            </li>
            <li>
              The DMS links the opened repair order to the original appointment
              receipt.
            </li>
            <li>
              Verified outcomes update the local model when its conservation
              gate opens. The next booking uses that revision.
            </li>
          </ol>
          <a href="#live">Try a synthetic appointment →</a>
        </article>
      </div>
      <section
        className="card panel predictive"
        aria-labelledby="predictive-service"
      >
        <span className="predictive-icon" aria-hidden="true">
          ◇
        </span>
        <div>
          <h2 id="predictive-service">Complementary to Predictive Service</h2>
          <p>
            CDK Predictive Service uses make, model, year and mileage to flag
            what might fail. The JM pilot uses the same DMS context to decide
            when to offer a visit, which slot is likely to be attended given
            prior show rate and advisor utilization, and how to follow up on a
            missed visit by rescheduling, calling or texting.
          </p>
          <a href="https://www.cdkglobal.com/ai-for-fixedops">
            CDK Predictive Service ↗
          </a>
        </div>
      </section>
      <IntegrationDiagram />
      <article className="card panel quote">
        <blockquote>“How will we measure success?”</blockquote>
        <small>
          <a href={sources.outcomes}>CDK Global · August 12, 2026</a>
        </small>
        <p>
          Track which recommendations led to shows, which factors distinguish
          slots, and which service types earn an open gate at each store.
          Compare attended bookings with the existing policy. Divide incremental
          pilot spend by additional attended bookings to measure cost per
          no-show avoided.
        </p>
        <a href="#fleet">Compare five fictional rooftops →</a>
      </article>
      <p className="method-note">
        CDK’s 2026 research found 49% of surveyed dealers actively used AI. The
        annual loss estimate assumes roughly $450 in revenue per missed repair
        order. NADA reports $508 in service and parts sales per customer repair
        order for June YTD 2026. A pilot needs each store’s contribution margin
        and backfill rate. <a href={sources.study}>CDK study</a> ·{" "}
        <a href={sources.adoption}>Survey figures</a> ·{" "}
        <a href={sources.solera}>Solera</a> ·{" "}
        <a href={sources.attendance}>Car Dealership Guy</a> ·{" "}
        <a href={sources.nada}>NADA, p. 11</a>
      </p>
    </>
  );
}
