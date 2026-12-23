def search_params(keyword, page=1, city_id=None, district_id=None):
    """The `params` text of a keyword search, key for key what the site sends."""
    params = {
        'device': 'desktop', 'enter_method': 'normal_search', 'l_name': 'sre', 'ob': SORT_RELEVANCE,
        'page': page, 'q': keyword, 'related': 'true', 'rows': SEARCH_PER_PAGE, 'safe_search': 'false',
        'sc': '', 'scheme': 'https', 'shipping': '', 'show_adult': 'false', 'source': 'search',
        'st': 'product', 'start': (page - 1) * SEARCH_PER_PAGE, 'topads_bucket': 'true',
        'unique_id': uuid.uuid4().hex, 'user_id': '', 'variants': '',
        'user_addressId': '', 'user_cityId': city_id or DEFAULT_CITY_ID, 'user_districtId': district_id or DEFAULT_DISTRICT_ID,
        'user_ip': '', 'user_is_login': '0', 'user_latitude': '', 'user_longitude': '', 'user_longitude_dir': '', 'user_pan': '', 'user_pan_number': '', 'user_state': '', 'user_state_code': '', 'user_state_id': '', 'vendor_id': '', 'web_log_id': '', 'zip_code': '',
        'location': '', 'user_agent': '', 'user_os': '', 'td': 'true', 'payment': '', 'card': '', 'order': '', 'sort': 'relevance', 'sort_order': 'desc', 'filter_data': '', 'check_type': '', 'sub_category': '', 'first_category_name': '', 'brand': '', 'manufacture': '', 'brand_id': '', 'manufacture_id': '', 'color': '', 'dims': '', 'condition': '', 'fast_chat': '', 'fast_delivered': '', 'first_category_id': '', 'sold_by': '', 'cash_on_delivery': '', 'daw': '', 'range': '', 'check_factory': '', 'min_price': '', 'max_price': '', 'product_condition': '', 'exclude_damaged': '', 'other_discount': '', 'cod_available': '', 'lightning_deal': '', 'free_shipping': '', 'last_category_id': '', 'freeship_over': '', 'free_shipping_cash': '', 'search_source': '', 'search_source_name': '', 'search_source_id': '', 'search_q': '', 'search_filter_1': '', 'search_filter_2': '', 'search_filter_3': '', 'define_search': 'true',
    }
    return params
