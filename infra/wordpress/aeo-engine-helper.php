<?php
/**
 * Plugin Name: AEO engine helper
 * Description: Lets the AEO engine (douphealth/aeo-optimization) save markup and link fixes without moving a post's modified date, and write the Yoast or Rank Math SEO title and description over the REST API. Nothing else.
 * Version: 1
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
 *   the post can change them. The values are the ones the page already shows in its <head>.
 *
 * It adds no settings, tables, options, cron jobs or front-end output.
 */

defined('ABSPATH') || exit;   // never run when the file is requested directly

// The guard lets the file and a Code Snippets copy coexist: the second one to load does nothing.
if (!defined('AEO_ENGINE_HELPER_VERSION')) {
    define('AEO_ENGINE_HELPER_VERSION', 1);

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
                    'features'   => array('keep_modified', 'seo_meta'),
                    'seo_plugin' => $seo,
                ));
            },
        ));
    });

    // keep_modified, step 1: the REST controller hands over the request just before it saves. Note the post id
    // when the request asks to keep the date and the current user may edit that post.
    foreach (array('post', 'page') as $aeo_engine_type) {
        add_filter("rest_pre_insert_{$aeo_engine_type}", function ($prepared, $request) {
            if (!empty($prepared->ID)
                && rest_sanitize_boolean($request->get_param('aeo_keep_modified'))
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
    add_action('init', function () {
        $keys = array('_yoast_wpseo_title', '_yoast_wpseo_metadesc', 'rank_math_title', 'rank_math_description');
        foreach (array('post', 'page') as $type) {
            foreach ($keys as $key) {
                register_post_meta($type, $key, array(
                    'type'              => 'string',
                    'single'            => true,
                    'show_in_rest'      => true,
                    'sanitize_callback' => 'sanitize_text_field',
                    'auth_callback'     => function ($allowed, $meta_key, $post_id) {
                        return current_user_can('edit_post', $post_id);
                    },
                ));
            }
        }
    });
}
