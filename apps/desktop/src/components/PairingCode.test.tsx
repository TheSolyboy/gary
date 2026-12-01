// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { PairingCode } from "./PairingCode";

afterEach(cleanup);

describe("PairingCode", () => {
  it("keeps the code hidden until asked, then shows it", () => {
    render(<PairingCode connection={{ url: "https://gary.example.com", token: "secret-token" }} />);
    expect(screen.queryByTestId("pairing-qr")).toBeNull();
    fireEvent.click(screen.getByTestId("pairing-show"));
    const qr = screen.getByTestId("pairing-qr");
    expect(qr.querySelectorAll("rect").length).toBeGreaterThan(100);
    expect(screen.queryByTestId("pairing-local")).toBeNull();
    fireEvent.click(screen.getByTestId("pairing-hide"));
    expect(screen.queryByTestId("pairing-qr")).toBeNull();
  });

  it("says when the address is one the phone cannot reach, and lets it be changed", () => {
    render(<PairingCode connection={{ url: "http://127.0.0.1:7317", token: "t" }} />);
    fireEvent.click(screen.getByTestId("pairing-show"));
    expect(screen.getByTestId("pairing-local")).toBeTruthy();
    fireEvent.change(screen.getByTestId("pairing-address"), { target: { value: "https://gary.example.com" } });
    expect(screen.queryByTestId("pairing-local")).toBeNull();
  });
});
