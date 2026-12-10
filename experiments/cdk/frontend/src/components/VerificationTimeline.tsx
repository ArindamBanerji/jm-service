export function VerificationTimeline() {
  return (
    <section className="verification-flow" aria-labelledby="verification-flow">
      <h3 id="verification-flow">Production Verification Flow</h3>
      <ol>
        <li>
          <time>09:30 AM</time>
          <span>Appointment scheduled for 10:00 AM · JM scores the slot</span>
        </li>
        <li>
          <time>10:00 AM</time>
          <span>Customer arrives</span>
        </li>
        <li>
          <time>10:14 AM</time>
          <span>
            RO #4471 opened · <b>VERIFIED SHOW</b>
            <small>14 minutes after the appointment time</small>
          </span>
        </li>
      </ol>
      <p className="alternate">Or, if no repair order opens</p>
      <ol>
        <li>
          <time>10:30 AM</time>
          <span>
            30-minute window expires · <b>VERIFIED NO-SHOW</b>
            <small>DMS auto-flag under the proposed pilot rule</small>
          </span>
        </li>
      </ol>
      <p>
        In this demo, use the buttons below to simulate attendance. In
        production, the DMS would verify attendance automatically.
      </p>
    </section>
  );
}
