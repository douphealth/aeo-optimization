<?php
/**
 * Plugin Name: AEO engine helper
 * Description: Lets the AEO engine (douphealth/aeo-optimization) save markup and link fixes without moving a post's modified date, write the Yoast or Rank Math SEO title, description and noindex setting over the REST API, and send the address of a post it merged into another one, once that address no longer has a published post, to the post it was merged into. Nothing else.
 * Version: 4
 *
 * Install: copy this file to wp-content/mu-plugins/ (must-use plugins load by themselves), or run
 * infra/install_helper.py, which adds it as a Code Snippets snippet where that plugin is installed.
 *
 * What it does, and why:
 * - GET /wp-json/aeo/v1/ping (logged-in users who can edit posts) tells the engine the helper is here, which
 *   features it offers and which SEO plugin runs. Without an answer the engine behaves as before.
 * - keep_modified: a REST save of a post or page that carries aeo_keep_modified=true, by a user who may edit that
 *   post, keeps the post's existing modified date. The engine sends it only for fixes that are not content
 *   changes (FAQ markup, one internal link, rel="sponsored" on affiliate links): Google asks for a page's date to
 *   change only with a substantial change, and SEO plugins copy the modified date into dateModified,
 *   article:modified_time and the sitemap lastmod. Content refreshes never send it.
 * - seo_meta: registers the Yoast and Rank Math title and description fields for posts and pages in the REST API,
 *   so an approved title or description can be saved without pasting it into wp-admin. Only users who may edit
 *   the post can change them. The values are the ones the page already shows in its <head>. The SEO plugin's own
 *   sanitizer stays in charge of its fields, so template variables such as %%date%% are kept.
 * - robots (version 3): registers the SEO plugin's per-post noindex field for posts and pages in the REST API, the
 *   same way and under the same rule (only users who may edit the post): Yoast's _yoast_wpseo_meta-robots-noindex
 *   ("1" noindex, "2" index, "0" or unset the site default) and Rank Math's rank_math_robots (a list such as
 *   ["noindex"]). The engine's pruning step (aeo/modules/prune.py) sets noindex on pages with no search, analytics
 *   or AI traffic over the stored history, keeps a backup of the old value and puts it back when the live page does
 *   not then serve a noindex robots meta. Writing the same value twice changes nothing. The SEO plugin's own
 *   sanitizer stays in charge where it registers one; otherwise only the plugin's documented values are stored.
 * - redirects (version 4): the engine's merge step (aeo/modules/consolidate.py) folds a thin post into the stronger
 *   post on the same topic, sets the thin post to draft (never trash) and asks for its old address to answer
 *   301 to the post it was merged into. The map (old path => post id) is one option, aeo_engine_redirects, not
 *   autoloaded. A visitor is redirected only when WordPress itself answers 404 for that path (so a post published
 *   there again, by the owner or by `aeo unmerge`, is always served, never redirected), only to a post that is
 *   published, and never to the same path. The old post's /feed/, /amp/, /page/N/ and /comment-page-N/ addresses
 *   go to the same post, and the query string goes along. GET/POST/DELETE /wp-json/aeo/v1/redirects list, add and
 *   remove entries: each needs a logged-in user who can edit others' posts (an editor or administrator); adding
 *   one also needs the right to edit the target post, removing one too while that post exists; WordPress's
 *   REST authentication decides who is logged in (an application password, or a cookie with a valid REST
 *   nonce), as for the other routes. An entry for an address that still has a published post stays dormant: the
 *   engine adds it just before it sets the post to draft, so the address never answers 404 in between.
 *
 * It adds no settings screens, tables, cron jobs or front-end output; its only option is the redirect map.
 */

defined('ABSPATH') || exit;   // never run when the file is requested directly

// The guard lets the file and a Code Snippets copy coexist: the second one to load does nothing.
if (!defined('AEO_ENGINE_HELPER_VERSION')) {
    define('AEO_ENGINE_HELPER_VERSION', 4);   // 2: SEO fields keep their template variables (%%date%%, %category%); 3: robots (noindex); 4: redirects

    add_action('rest_api_init', function () {
        register_rest_route('aeo/v1', '/ping', array(
            'methods'             => 'GET',
            'permission_callback' => function () {
                return current_user_can('edit_posts');
            },
            'callback'            => function () {
                $seo = 'none';
                if (defined('WPSEO_VERSION')) {
                    $seo = 'yoast';
                } elseif (defined('RANK_MATH_VERSION') || class_exists('RankMath')) {
                    $seo = 'rankmath';
                }
                return rest_ensure_response(array(
                    'version'    => AEO_ENGINE_HELPER_VERSION,
                    'features'   => array('keep_modified', 'seo_meta', 'robots', 'redirects'),
                    'extras'     => array('purge_cache', 'header_keep_modified'),
                    'seo_plugin' => $seo,
                ));
            },
        ));
        register_rest_route('aeo/v1', '/purge-cache', array(
            'methods'             => 'POST',
            'permission_callback' => function () {
                return current_user_can('edit_posts');
            },
            'callback'            => function ($request) {
                $post_id = (int) $request->get_param('post_id');
                $url     = esc_url_raw((string) $request->get_param('url'));
                $purged  = array();
                if ($post_id > 0) {
                    clean_post_cache($post_id);
                    $purged[] = 'wp_core';
                    if (has_action('litespeed_purge_post')) {
                        do_action('litespeed_purge_post', $post_id);
                        $purged[] = 'litespeed';
                    }
                    if (function_exists('rocket_clean_post')) {
                        rocket_clean_post($post_id);
                        $purged[] = 'wp_rocket';
                    }
                    if (function_exists('w3tc_flush_post')) {
                        w3tc_flush_post($post_id);
                        $purged[] = 'w3tc';
                    }
                    if (function_exists('wp_cache_post_change')) {
                        wp_cache_post_change($post_id);
                        $purged[] = 'wp_super_cache';
                    }
                    if (function_exists('sg_cachepress_purge_cache') && $url) {
                        sg_cachepress_purge_cache($url);
                        $purged[] = 'sg_optimizer';
                    }
                }
                if ($url && has_action('litespeed_purge_url')) {
                    do_action('litespeed_purge_url', $url);
                    $purged[] = 'litespeed_url';
                }
                return rest_ensure_response(array('ok' => true, 'post_id' => $post_id, 'purged' => array_values(array_unique($purged))));
            },
        ));
    });

    // keep_modified, step 1: the REST controller hands over the request just before it saves. Note the post id
    // when the request asks to keep the date (aeo_keep_modified=true OR header X-AEO-Keep-Modified: 1).
    foreach (array('post', 'page') as $aeo_engine_type) {
        add_filter("rest_pre_insert_{$aeo_engine_type}", function ($prepared, $request) {
            $want_keep = rest_sanitize_boolean($request->get_param('aeo_keep_modified'))
                || rest_sanitize_boolean($request->get_header('x_aeo_keep_modified'));
            if (!empty($prepared->ID)
                && $want_keep
                && current_user_can('edit_post', $prepared->ID)) {
                $GLOBALS['aeo_engine_keep_modified'][(int) $prepared->ID] = true;
            }
            return $prepared;
        }, 10, 2);
    }
    unset($aeo_engine_type);

    // keep_modified, step 2: wp_insert_post sets the modified date to now; put the stored one back for that post
    // only. Revisions are new rows (no ID yet), so they are never matched.
    add_filter('wp_insert_post_data', function ($data, $postarr) {
        $id = isset($postarr['ID']) ? (int) $postarr['ID'] : 0;
        if ($id && !empty($GLOBALS['aeo_engine_keep_modified'][$id])) {
            $old = get_post($id);
            if ($old) {
                $data['post_modified']     = $old->post_modified;
                $data['post_modified_gmt'] = $old->post_modified_gmt;
            }
        }
        return $data;
    }, 99, 2);

    // seo_meta: the Yoast and Rank Math fields over REST. The leading underscore makes the Yoast keys protected
    // meta, so the auth callback is what allows the write: only a user who may edit that post.
    // Sanitizing: a sanitize_callback registered for a post type runs instead of the SEO plugin's own sanitizer for
    // that key, on every save (wp-admin, bulk editor, REST). Core's sanitize_text_field strips %XX octets, which eats
    // template variables (%%date%% becomes %te%%, %category% becomes tegory%). So a key whose SEO plugin sanitizes it
    // (Yoast: %%variable%%-safe) keeps that sanitizer; any other key gets sanitize_text_field without the octet step.
    $aeo_engine_seo_text = function ($value) {
        if (is_array($value) || is_object($value)) {
            return '';
        }
        $value = wp_check_invalid_utf8((string) $value);
        if (strpos($value, '<') !== false) {
            $value = wp_pre_kses_less_than($value);
            $value = wp_strip_all_tags($value, false);
            $value = str_replace("<\n", "&lt;\n", $value);
        }
        return trim(preg_replace('/[\r\n\t ]+/', ' ', $value));
    };
    // late, so the SEO plugin has registered its own sanitizers by then
    add_action('init', function () use ($aeo_engine_seo_text) {
        $keys = array('_yoast_wpseo_title', '_yoast_wpseo_metadesc', 'rank_math_title', 'rank_math_description');
        foreach (array('post', 'page') as $type) {
            foreach ($keys as $key) {
                $args = array(
                    'type'          => 'string',
                    'single'        => true,
                    'show_in_rest'  => true,
                    'auth_callback' => function ($allowed, $meta_key, $post_id) {
                        return current_user_can('edit_post', $post_id);
                    },
                );
                if (!has_filter("sanitize_post_meta_{$key}")) {
                    $args['sanitize_callback'] = $aeo_engine_seo_text;
                }
                register_post_meta($type, $key, $args);
            }
            // robots: Yoast's noindex switch, a string of its documented values only
            $args = array(
                'type'          => 'string',
                'single'        => true,
                'show_in_rest'  => true,
                'auth_callback' => function ($allowed, $meta_key, $post_id) {
                    return current_user_can('edit_post', $post_id);
                },
            );
            if (!has_filter('sanitize_post_meta__yoast_wpseo_meta-robots-noindex')) {
                $args['sanitize_callback'] = function ($value) {
                    $value = is_scalar($value) ? trim((string) $value) : '';
                    return in_array($value, array('0', '1', '2'), true) ? $value : '';
                };
            }
            register_post_meta($type, '_yoast_wpseo_meta-robots-noindex', $args);
            // robots: Rank Math's directive list (stored as an array), its documented directives only
            $args = array(
                'type'          => 'array',
                'single'        => true,
                'show_in_rest'  => array('schema' => array('type' => 'array', 'items' => array('type' => 'string'))),
                'auth_callback' => function ($allowed, $meta_key, $post_id) {
                    return current_user_can('edit_post', $post_id);
                },
            );
            if (!has_filter('sanitize_post_meta_rank_math_robots')) {
                $args['sanitize_callback'] = function ($value) {
                    $known = array('index', 'noindex', 'follow', 'nofollow', 'noarchive', 'noimageindex', 'nosnippet');
                    $value = is_array($value) ? array_filter($value, 'is_scalar') : array();
                    return array_values(array_unique(array_intersect(array_map('strval', $value), $known)));
                };
            }
            register_post_meta($type, 'rank_math_robots', $args);
        }
    }, 99);
    unset($aeo_engine_seo_text);

    // redirects (version 4). A map key is the old address's path, without its trailing slash and in lower case
    // (WordPress links percent-encode non-ASCII slugs; the case of the hex digits may differ between two copies).
    // Only plain site paths: no query, fragment or space, nothing under wp-admin, wp-json, wp-content, wp-includes.
    $aeo_engine_redirect_key = function ($path) {
        if (!is_string($path) || strlen($path) > 300 || !preg_match('#^/[A-Za-z0-9._~%!$&\'()*+,;=:@/-]+$#', $path)) {
            return '';
        }
        $key = strtolower(rtrim($path, '/'));
        if ($key === '' || preg_match('#^/(wp-admin|wp-json|wp-content|wp-includes|wp-login\.php|xmlrpc\.php|feed)(/|$)#', $key)) {
            return '';
        }
        return $key;
    };
    $aeo_engine_redirect_map = function () {
        $map = get_option('aeo_engine_redirects', array());
        return is_array($map) ? $map : array();
    };

    // Visitors: only when WordPress answers 404 for the path (the merged post is no longer published there), only to
    // a published post or page, never to the same path. Before redirect_canonical (priority 10), whose 404 guess
    // would otherwise send the visitor to whichever post has a similar slug.
    add_action('template_redirect', function () use ($aeo_engine_redirect_map) {
        if (!is_404()) {
            return;
        }
        $map = $aeo_engine_redirect_map();
        if (!$map) {
            return;
        }
        $uri = isset($_SERVER['REQUEST_URI']) ? (string) wp_unslash($_SERVER['REQUEST_URI']) : '';
        $key = strtolower(rtrim((string) wp_parse_url($uri, PHP_URL_PATH), '/'));
        // the old post's feed, AMP copy and paged or comment-paged addresses go to the same post
        if ($key !== '' && !isset($map[$key])) {
            $key = (string) preg_replace('#/(feed(/[a-z0-9_-]+)?|amp|page/\d+|comment-page-\d+)$#', '', $key);
        }
        if ($key === '' || !isset($map[$key])) {
            return;
        }
        $target = get_post((int) $map[$key]);
        if (!$target || $target->post_status !== 'publish' || !in_array($target->post_type, array('post', 'page'), true)) {
            return;
        }
        $to = get_permalink($target);
        if (!$to || strtolower(rtrim((string) wp_parse_url($to, PHP_URL_PATH), '/')) === $key) {
            return;
        }
        // the query string goes along (campaign tags); wp_safe_redirect sanitizes it and keeps the visitor on this site
        $query = (string) wp_parse_url($uri, PHP_URL_QUERY);
        if ($query !== '') {
            $to .= (strpos($to, '?') === false ? '?' : '&') . $query;
        }
        wp_safe_redirect($to, 301, 'AEO engine');
        exit;
    }, 1);

    // The engine: list, add, remove. WordPress's REST authentication decides who is logged in (application password,
    // or a cookie with a valid REST nonce); these checks decide what that user may do.
    add_action('rest_api_init', function () use ($aeo_engine_redirect_key, $aeo_engine_redirect_map) {
        register_rest_route('aeo/v1', '/redirects', array(
            array(
                'methods'             => 'GET',
                'permission_callback' => function () {
                    return current_user_can('edit_others_posts');
                },
                'callback'            => function () use ($aeo_engine_redirect_map) {
                    $out = array();
                    foreach ($aeo_engine_redirect_map() as $path => $id) {
                        $out[] = array('path' => (string) $path, 'post_id' => (int) $id);
                    }
                    return rest_ensure_response(array('redirects' => $out));
                },
            ),
            array(
                'methods'             => 'POST',
                'permission_callback' => function ($request) {
                    $id = (int) $request->get_param('post_id');
                    return current_user_can('edit_others_posts') && $id > 0 && current_user_can('edit_post', $id);
                },
                'callback'            => function ($request) use ($aeo_engine_redirect_key, $aeo_engine_redirect_map) {
                    $key = $aeo_engine_redirect_key($request->get_param('path'));
                    $id = (int) $request->get_param('post_id');
                    if ($key === '') {
                        return new WP_Error('aeo_bad_path', 'path must be a plain site path such as /old-post/', array('status' => 400));
                    }
                    $target = get_post($id);
                    if (!$target || $target->post_status !== 'publish' || !in_array($target->post_type, array('post', 'page'), true)) {
                        return new WP_Error('aeo_bad_target', 'the target must be a published post or page', array('status' => 400));
                    }
                    $to = get_permalink($target);
                    if (!$to || strtolower(rtrim((string) wp_parse_url($to, PHP_URL_PATH), '/')) === $key) {
                        return new WP_Error('aeo_loop', 'the target is served at this same path', array('status' => 400));
                    }
                    $map = $aeo_engine_redirect_map();
                    if (!isset($map[$key]) && count($map) >= 2000) {
                        return new WP_Error('aeo_full', 'the redirect map holds 2000 entries', array('status' => 400));
                    }
                    $map[$key] = $id;
                    update_option('aeo_engine_redirects', $map, false);
                    return rest_ensure_response(array('path' => $key, 'post_id' => $id, 'target' => $to));
                },
            ),
            array(
                'methods'             => 'DELETE',
                'permission_callback' => function () {
                    return current_user_can('edit_others_posts');
                },
                'callback'            => function ($request) use ($aeo_engine_redirect_key, $aeo_engine_redirect_map) {
                    $key = $aeo_engine_redirect_key($request->get_param('path'));
                    $map = $aeo_engine_redirect_map();
                    if ($key === '' || !isset($map[$key])) {
                        return rest_ensure_response(array('path' => $key, 'removed' => false));
                    }
                    // a target that no longer exists (deleted) can still be taken out of the map
                    if (get_post((int) $map[$key]) && !current_user_can('edit_post', (int) $map[$key])) {
                        return new WP_Error('aeo_forbidden', 'this user may not edit the target post', array('status' => 403));
                    }
                    unset($map[$key]);
                    update_option('aeo_engine_redirects', $map, false);
                    return rest_ensure_response(array('path' => $key, 'removed' => true));
                },
            ),
        ));
    });
    unset($aeo_engine_redirect_key, $aeo_engine_redirect_map);
}
