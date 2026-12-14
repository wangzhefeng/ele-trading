"""用户侧理想效率储能样例。"""

from ele_trading.user_side_dispatch.interfaces import UserSideBESSParams


def ideal_bess() -> UserSideBESSParams:
    return UserSideBESSParams(
        capacity=10.0,
        soc_min=0.0,
        soc_max=10.0,
        p_ch_max=5.0,
        p_dis_max=5.0,
        eta_ch=1.0,
        eta_dis=1.0,
    )
