@pytest.mark.parametrize(
    "currency",
    [
        "aed",
        "US",
        "USDD",
    ],
)
def test_invalid_valuation_currency_is_rejected(session, currency):
    org = make_org(session)
    collateral = make_collateral(org)
    session.add(collateral)
    session.flush()

    collateral.valuations.append(
        Valuation(
            value_amount=Decimal("100.00"),
            currency=currency,
            valuation_date=date(2026, 1, 1),
            is_synthetic=True,
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()
