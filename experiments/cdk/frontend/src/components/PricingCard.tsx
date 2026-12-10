export function PricingCard() {
  return (
    <section className="card panel pilot-price" aria-labelledby="pilot-price">
      <div>
        <h2 id="pilot-price">Pilot Pricing</h2>
        <p>
          <b>$149/mo</b> per rooftop · Includes 2,000 scored appointments per
          month.
        </p>
        <dl>
          <dt>Additional scoring</dt>
          <dd>$0.02 per appointment</dd>
          <dt>Pilot</dt>
          <dd>3 rooftops × 90 days, no commitment</dd>
          <dt>Includes</dt>
          <dd>JM API, factor extraction config, weekly accuracy report</dd>
        </dl>
        <small>
          Pricing is illustrative. Pilot terms negotiated per dealer group.
        </small>
      </div>
      <a
        className="pilot-cta"
        href="mailto:banerji.arindam@gmail.com?subject=CDK%20JM%20Pilot%20Inquiry"
      >
        Start a 90-Day Pilot
      </a>
    </section>
  );
}
